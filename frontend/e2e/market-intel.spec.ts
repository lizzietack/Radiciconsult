import { expect, test } from "@playwright/test";

const KEY = process.env.E2E_FORBIDDEN_SECRET;

test.describe("against the real stack", () => {
  test("overview lists the configured providers with a real status", async ({ page }) => {
    await page.goto("/");
    // Twelve Data is the default market data provider; OANDA is only listed when selected.
    for (const p of ["twelvedata", "fred", "finnhub"]) {
      await expect(page.getByTestId(`provider-${p}`)).toBeVisible();
    }
    await expect(page.getByTestId("provider-oanda")).toHaveCount(0);
    await expect(page.getByTestId("credits-twelvedata")).toContainText("/800");
  });

  test("gold page names the real price source", async ({ page }) => {
    await page.goto("/gold");
    await expect(page.getByTestId("price-source")).toContainText("Twelve Data");
    await expect(page.locator("main")).not.toContainText("OANDA");
  });

  test("gold page offers all seven timeframes", async ({ page }) => {
    await page.goto("/gold");
    const tabs = page.getByRole("tablist", { name: "Timeframe" });
    for (const tf of ["M5", "M15", "M30", "H1", "H4", "D1", "W1"]) {
      await expect(tabs.getByRole("tab", { name: tf, exact: true })).toBeVisible();
    }
  });

  test("pages show honest empty or real states, never placeholders", async ({ page }) => {
    for (const path of ["/markets", "/news", "/calendar", "/gold"]) {
      await page.goto(path);
      await expect(page.getByTestId("planned")).toHaveCount(0);
      await expect(page.locator("main")).not.toContainText(/lorem|sample data|placeholder/i);
    }
  });

  test("Claude judge panel shows a real state", async ({ page, request }) => {
    expect((await request.get("/api/hq/judge/XAUUSD/latest")).status()).toBe(200);
    expect((await request.post("/api/hq/judge/XAUUSD")).status()).toBe(405); // the browser cannot spend API calls
    await page.goto("/");
    await expect(page.getByTestId("panel-judge")).toContainText(/not configured|No judgement yet|BULLISH|BEARISH|NEUTRAL|NO TRADE|turned off/);
  });

  test("proxy forwards only allow-listed read paths", async ({ request }) => {
    expect((await request.get("/api/hq/providers")).status()).toBe(200);
    expect((await request.get("/api/hq/system/workers")).status()).toBe(404);
    expect((await request.get("/api/hq/../../health/live")).status()).toBe(404);
    expect((await request.post("/api/hq/providers")).status()).toBe(405);
  });

  test("proxy responses never contain the API key", async ({ request }) => {
    test.skip(!KEY, "set E2E_FORBIDDEN_SECRET");
    for (const p of ["providers", "market/quotes", "news?limit=5"]) {
      expect((await (await request.get(`/api/hq/${p}`)).text()).includes(KEY!)).toBe(false);
    }
  });
});

test.describe("rendering with mocked API responses (UI only, not data integration)", () => {
  test("candlestick chart renders candles and freshness", async ({ page }) => {
    const start = Date.UTC(2026, 11, 1, 0, 0) / 1000;
    const candles = Array.from({ length: 50 }, (_, i) => {
      const o = 2600 + i;
      return { ts: new Date((start + i * 3600) * 1000).toISOString(), open: o, high: o + 3, low: o - 2, close: o + 1, volume: 10, complete: true };
    });
    await page.route("**/api/hq/market/candles/XAUUSD*", (r) => r.fulfill({ json: {
      instrument: "XAUUSD", timeframe: "H1", provider: "mock", volume_type: "tick",
      freshness: { status: "fresh", latest: candles[49].ts }, validation: { status: "valid", issues: [] }, candles,
    } }));
    await page.goto("/gold");
    await expect(page.getByTestId("candle-chart").locator("canvas").first()).toBeVisible();
    await expect(page.getByTestId("freshness")).toHaveText("fresh");
  });

  test("a last-price quote shows spread as n/a, never 0", async ({ page }) => {
    const ts = new Date().toISOString();
    await page.route("**/api/hq/market/summary/XAUUSD", (r) => r.fulfill({ json: {
      quote: { instrument: "XAUUSD", asset_class: "metal", display_name: "Gold", bid: 2655.12, ask: 2655.12, mid: 2655.12,
        spread: null, quote_type: "last", ts, provider: "twelvedata", tradeable: true, age_seconds: 30, retrieved_at: ts },
      daily: null,
    } }));
    await page.goto("/gold");
    const header = page.getByTestId("price-header");
    await expect(header).toContainText("2655.12");
    await expect(header).toContainText("spread n/a");
    await expect(header).not.toContainText("bid");
  });

  test("a stored Claude verdict is rendered with its reasoning", async ({ page }) => {
    const ts = new Date().toISOString();
    await page.route("**/api/hq/judge/XAUUSD/latest", (r) => r.fulfill({ json: {
      judge: { configured: true, enabled: true, model: "claude-opus-5-5", effort: "high", interval_minutes: 60, calls_today: 3, max_calls_per_day: 24 },
      verdict: { id: "v1", instrument: "XAUUSD", created_at: ts, status: "ok", direction: "BEARISH", confidence: 58,
        verdict: { summary: "Rising real yields weigh on gold.", horizon: "1-3 days", key_drivers: ["DFII10 up"], risks: ["NFP Friday"],
          invalidation: "H4 close above 2680", data_concerns: ["M5 feed stale"] },
        requested_model: "claude-opus-5-5", served_model: "claude-opus-5-5", effort: "high", error: null,
        snapshot: { id: "s1", validation_status: "warning", as_of: ts } },
    } }));
    await page.goto("/gold");
    const card = page.getByTestId("judge-verdict");
    await expect(card).toContainText("BEARISH");
    await expect(card).toContainText("58% confidence");
    await expect(card).toContainText("H4 close above 2680");
    await expect(card).toContainText("M5 feed stale");
    await expect(card).toContainText("3/24");
  });
});
