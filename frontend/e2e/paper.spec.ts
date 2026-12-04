import { expect, test } from "@playwright/test";

test.describe("Phase 6 paper trading against the real stack", () => {
  test("paper endpoints are read-only and the pages show the real (possibly empty) account", async ({ page, request }) => {
    const a = await request.get("/api/hq/paper/account");
    expect(a.status()).toBe(200);
    const body = await a.json();
    expect(typeof body.account.equity).toBe("number");
    expect(body.assumptions.partial_fills).toMatch(/not modelled/);
    for (const p of ["account", "orders", "positions", "performance"]) {
      expect((await request.post(`/api/hq/paper/${p}`)).status()).toBe(405);
    }

    await page.goto("/paper");
    await expect(page.getByTestId("paper-account")).toContainText("starting balance");
    await expect(page.getByTestId("paper-open")).toContainText(/No open paper position|LONG|SHORT/);
    await expect(page.getByTestId("paper-assumptions")).toContainText("stop-market");
    await page.goto("/performance");
    await expect(page.getByTestId("perf-metrics")).toContainText("win rate");
    await page.goto("/");
    await expect(page.getByTestId("panel-paper")).toContainText("paper equity");
    for (const path of ["/paper", "/performance"]) {
      await page.goto(path);
      await expect(page.locator("main")).not.toContainText(/lorem|sample data|placeholder value/i);
    }
  });
});

test.describe("rendering with mocked API responses (UI only, not data integration)", () => {
  const at = (h: number) => `2026-12-04T${String(h).padStart(2, "0")}:00:00+00:00`;
  const assumptions = {
    spread_usd: 0.35, slippage_usd: 0.1, commission_per_oz: 0, swap_long_per_oz_night: 0.4, swap_short_per_oz_night: 0.1,
    latency_seconds: 2, tp_trade_through_usd: 0.1, order_ttl_minutes: 30, signal_max_age_minutes: 20, max_hold_hours: 72,
    max_leverage: 10, risk_per_trade_pct: 1, min_rr: 1.5, partial_fills: "not modelled (all-or-nothing orders)",
  };
  const closed = (id: string, h: number, net: number, reason: string) => ({
    id, consensus_id: "c" + id, instrument: "XAUUSD", side: "long", qty: 2.5, entry_price: 4000.3, entry_mid: 4000, stop: 3960,
    target: 4080, planned_rr: 2, rr_at_fill: 1.98, risk_usd: 101, opened_at: at(h - 2), max_hold_until: at(h + 70), status: "closed",
    closed_at: at(h), exit_price: 4080, exit_reason: reason, gross_pnl: net + 2, execution_cost: 1.5, commission: 0, swap: 0.5,
    net_pnl: net, r_multiple: net / 101,
  });

  test("paper page shows the open position, refused orders with reasons, and closed trades", async ({ page }) => {
    await page.route("**/api/hq/paper/account", (r) => r.fulfill({ json: {
      account: { id: "a", created_at: at(1), currency: "USD", starting_balance: 10000, balance: 10150, floating_pnl: -12.5, equity: 10137.5, return_pct: 1.38 },
      enabled: true, pending_orders: [], assumptions, mark: { price: 4010, at: at(9), source: "quote" },
      open_position: { ...closed("p9", 9, 0, "target"), status: "closed", side: "short", closed_at: null, exit_price: null, exit_reason: null,
        net_pnl: null, floating_pnl: -12.5, mark: { price: 4010, at: at(9), source: "quote" } },
    } }));
    await page.route("**/api/hq/paper/orders*", (r) => r.fulfill({ json: [
      { id: "o2", consensus_id: "c2", position_id: null, purpose: "open", side: "buy", status: "rejected",
        reason: "reward:risk at the fill price is 0.80, below the minimum 1.5", requested_at: at(8), decision: "BUY", plan: {},
        qty: null, filled_at: null, fill_price: null, fill_mid: null, spread_cost: null, slippage: null, price_source: null },
      { id: "o1", consensus_id: "c1", position_id: null, purpose: "open", side: "buy", status: "filled", reason: null,
        requested_at: at(6), decision: "STRONG_BUY", plan: {}, qty: 2.5, filled_at: at(6), fill_price: 4000.3, fill_mid: 4000,
        spread_cost: 0.2, slippage: 0.1, price_source: "quote" },
    ] }));
    await page.route("**/api/hq/paper/positions*", (r) => r.fulfill({ json: [closed("1", 8, 150, "gap_stop")] }));
    await page.goto("/paper");
    await expect(page.getByTestId("paper-account")).toContainText("$10,137.50");
    await expect(page.getByTestId("paper-open")).toContainText("SHORT 2.50 oz");
    await expect(page.getByTestId("paper-open")).toContainText("−$12.50");
    const orders = page.getByTestId("paper-orders");
    await expect(orders).toContainText("rejected");
    await expect(orders).toContainText("below the minimum 1.5");
    await expect(orders).toContainText("STRONG BUY");
    await expect(page.getByTestId("paper-closed")).toContainText("stop (gapped through)");
    await expect(page.getByTestId("paper-closed")).toContainText("+$150.00");
  });

  test("performance shows metrics and draws the equity and drawdown curves", async ({ page }) => {
    await page.route("**/api/hq/paper/performance", (r) => r.fulfill({ json: {
      since: at(0), has_decisions: true,
      summary: { trades: 3, wins: 1, losses: 2, win_rate_pct: 33.3, profit_factor: 0.67, net_pnl: -50, gross_pnl: -30,
        avg_win: 100, avg_loss: -75, avg_planned_rr: 1.83, avg_r_multiple: -0.17,
        costs: { execution: 18, commission: 0, swap: 2 }, exit_reasons: { target: 1, stop: 1, gap_stop: 1 } },
      equity_curve: [{ at: at(0), equity: 10000 }, { at: at(2), equity: 10100 }, { at: at(4), equity: 10050 }, { at: at(6), equity: 9950 }],
      drawdown: { max_usd: 150, max_pct: 1.49, current_pct: 1.49, series: [0, 0, 0.5, 1.49].map((d, i) => ({ at: at(i * 2), drawdown_pct: d })) },
    } }));
    await page.goto("/performance");
    const m = page.getByTestId("perf-metrics");
    await expect(m).toContainText("33.3%");
    await expect(m).toContainText("0.67");
    await expect(m).toContainText("1.49%");
    await expect(page.getByTestId("equity-chart").locator("canvas").first()).toBeVisible();
    await expect(page.getByTestId("drawdown-chart").locator("canvas").first()).toBeVisible();
    await expect(page.getByTestId("perf-costs")).toContainText("$18.00");
    await expect(page.getByTestId("perf-trades")).toContainText("closed by stop (gapped through)");
  });
});
