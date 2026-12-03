import { expect, test } from "@playwright/test";

const KEY = process.env.E2E_FORBIDDEN_SECRET;

test.describe("against the real stack", () => {
  test("overview lists all three data providers with a real status", async ({ page }) => {
    await page.goto("/");
    for (const p of ["oanda", "fred", "finnhub"]) {
      await expect(page.getByTestId(`provider-${p}`)).toBeVisible();
    }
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
});
