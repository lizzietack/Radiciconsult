import { expect, test } from "@playwright/test";

test.describe("Markets against the real stack (no MT5 bridge here; Binance may be unreachable)", () => {
  test("lists every market, gold always on; writes are same-origin only; the MT5 check reports why it cannot connect", async ({ page, request, baseURL }) => {
    const origin = { origin: new URL(baseURL!).origin };
    const ov = await (await request.get("/api/hq/markets")).json();
    const syms = ov.markets.map((m: { symbol: string }) => m.symbol);
    expect(syms).toEqual(["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "NZDUSD", "USDCHF", "USDCAD", "BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"]);
    const gold = ov.markets[0];
    expect(gold.always_on && gold.enabled).toBe(true);
    expect(ov.markets.find((m: { symbol: string }) => m.symbol === "EURUSD").provider).toBe("mt5");
    expect(ov.markets.find((m: { symbol: string }) => m.symbol === "ETHUSD").provider).toBe("binance");

    expect((await request.put("/api/hq/markets/ETHUSD", { data: { enabled: true } })).status()).toBe(403);
    expect((await request.put("/api/hq/markets/XAUUSD", { data: { enabled: false }, headers: origin })).status()).toBe(422);
    expect((await request.post("/api/hq/markets/ETHUSD/analyse", { headers: origin })).status()).toBe(409); // switched off
    expect((await request.delete("/api/hq/markets/ETHUSD", { headers: origin })).status()).toBe(405);
    const chk = await (await request.post("/api/hq/markets/mt5/check", { headers: origin })).json();
    expect(chk.reachable).toBe(false);
    expect(chk.error).toBeTruthy();

    await page.goto("/markets");
    await expect(page.getByTestId("market-XAUUSD")).toContainText("always on");
    await expect(page.getByTestId("panel-mt5")).toContainText("read-only");
    await page.getByRole("button", { name: "Check bridge" }).click();
    await expect(page.getByTestId("mt5-result")).toContainText("not reachable");
  });
});

test.describe("Markets with mocked API responses (UI only: no MT5, Binance or model is involved)", () => {
  const row = (symbol: string, extra: Record<string, unknown> = {}) => ({
    symbol, display_name: symbol, asset_class: symbol === "XAUUSD" ? "metal" : symbol.endsWith("USD") && symbol.startsWith("BTC") ? "crypto" : "fx",
    provider: symbol === "XAUUSD" ? "twelvedata" : symbol.startsWith("BTC") ? "binance" : "mt5", source: "simulated",
    enabled: symbol === "XAUUSD", always_on: symbol === "XAUUSD", unit: "units", quote: null, change: null, h1: null,
    latest_decision: null, running: false, ...extra,
  });
  const overview = (eur: Record<string, unknown>) => ({
    markets: [row("XAUUSD"), row("EURUSD", eur), row("BTCUSD")],
    providers: { mt5: { configured: true }, binance: { configured: true } }, now: "2026-12-05T10:00:00+00:00",
  });

  test("switch a market on, run its analysis, then pick it on the Consensus page", async ({ page }) => {
    let eur: Record<string, unknown> = {};
    const writes: string[] = [];
    await page.route("**/api/hq/markets", (r) => r.fulfill({ json: overview(eur) }));
    await page.route("**/api/hq/markets/EURUSD", async (r) => {
      writes.push(`${r.request().method()} ${JSON.stringify(r.request().postDataJSON())}`);
      eur = { enabled: true, quote: { bid: 1.08501, ask: 1.08509, ts: "2026-12-05T10:00:00+00:00", age_seconds: 5, provider: "mt5" },
        h1: { freshness: { status: "fresh" }, bars: 500 } };
      await r.fulfill({ json: { symbol: "EURUSD", enabled: true, sync_task_id: "t" } });
    });
    await page.route("**/api/hq/markets/EURUSD/analyse", async (r) => {
      writes.push("POST analyse");
      eur = { ...eur, running: true };
      await r.fulfill({ status: 202, json: { symbol: "EURUSD", task_id: "t" } });
    });

    await page.goto("/markets");
    const line = page.getByTestId("market-EURUSD");
    await line.getByRole("checkbox", { name: "Show EURUSD" }).click();
    await expect(line.getByRole("checkbox")).toBeChecked();
    await expect(line).toContainText("1.08505");
    await expect(line).toContainText("H1 fresh");
    await line.getByRole("button", { name: "Run analysis" }).click();
    await expect(line).toContainText("analysing…");
    expect(writes).toEqual(['PUT {"enabled":true}', "POST analyse"]);

    await page.goto("/consensus");
    await expect(page.getByRole("heading", { name: "Consensus Centre · XAUUSD" })).toBeVisible();
    await page.getByTestId("market-picker").selectOption("EURUSD");
    await expect(page).toHaveURL(/\/consensus\?symbol=EURUSD$/);
    await expect(page.getByRole("heading", { name: "Consensus Centre · EURUSD" })).toBeVisible();
  });

  test("alert links for a market lead to its decision", async ({ page }) => {
    await page.goto("/markets/eurusd");
    await expect(page).toHaveURL(/\/consensus\?symbol=EURUSD$/);
  });
});

test("the proxy limits repeated writes to one path (429 after 10 a minute)", async ({ request, baseURL }) => {
  const headers = { origin: new URL(baseURL!).origin };
  const codes: number[] = [];
  for (let i = 0; i < 11; i++) codes.push((await request.post("/api/hq/markets/XRPUSD/refresh", { headers })).status());
  // 409 = switched off, refused by the backend but counted. Earlier runs within the minute may already
  // have used some of the 10, so only the totals are fixed.
  expect(codes.every((c) => c === 409 || c === 429)).toBe(true);
  expect(codes.filter((c) => c === 409).length).toBeLessThanOrEqual(10);
  expect(codes[10]).toBe(429);
});
