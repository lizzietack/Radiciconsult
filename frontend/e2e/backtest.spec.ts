import { expect, test } from "@playwright/test";

test.describe("backtesting against the real stack", () => {
  test("coverage and options are served; only same-origin, valid runs pass; a run reports its real outcome", async ({ page, request, baseURL }) => {
    const origin = { origin: new URL(baseURL!).origin };
    const ov = await (await request.get("/api/hq/backtests")).json();
    expect(typeof ov.coverage.H1.bars).toBe("number");
    expect(ov.options.signals.map((s: { key: string }) => s.key)).toEqual(["h4_structure", "ema_trend"]);
    expect(ov.options.rules_settings.map((s: { key: string }) => s.key)).toContain("risk_min_rr");

    const body = { kind: "rules", start: "2026-10-01", end: "2026-11-01" };
    expect((await request.post("/api/hq/backtests", { data: body })).status()).toBe(403);
    expect((await request.post("/api/hq/backtests", { data: body, headers: { origin: "https://evil.example" } })).status()).toBe(403);
    const bad = await request.post("/api/hq/backtests", { data: { ...body, settings: { risk_min_rr: 99 } }, headers: origin });
    expect(bad.status()).toBe(422);
    expect((await bad.json()).detail).toContain("between 1 and 5");
    expect((await request.post("/api/hq/backtests", { data: { ...body, settings: { trading_mode: "live" } }, headers: origin })).status()).toBe(422);
    expect((await request.post("/api/hq/backtests/123", { headers: origin })).status()).toBe(405);

    await page.goto("/backtest");
    await expect(page.getByTestId("bt-history")).toContainText("H1 bars");
    await page.getByLabel("From", { exact: true }).fill("2026-10-01");
    await page.getByLabel("To", { exact: true }).fill("2026-11-01");
    await page.getByRole("button", { name: "Run backtest" }).click();
    // Whatever is stored, the run ends in a real state: a result, or a failure that says why.
    await expect(page.getByTestId("bt-failed").or(page.getByTestId("bt-rules-result"))).toBeVisible({ timeout: 30_000 });
    await expect(page.locator("main")).not.toContainText(/lorem|sample data|placeholder value/i);
  });
});

test.describe("rendering with mocked API responses (UI only, not data integration)", () => {
  const summary = { trades: 2, wins: 1, losses: 1, win_rate_pct: 50, profit_factor: 1.6, net_pnl: 60, gross_pnl: 75, avg_win: 160, avg_loss: -100, avg_planned_rr: 1.8, avg_r_multiple: 0.3, costs: { execution: 10, commission: 0, swap: 5 }, exit_reasons: { target: 1, stop: 1 }, final_balance: 10060 };
  const trade = (n: number, side: string, net: number, why: string) => ({
    side, decided_at: `2026-11-0${n}T08:00:00+00:00`, opened_at: `2026-11-0${n}T08:00:00+00:00`, closed_at: `2026-11-0${n}T15:00:00+00:00`,
    qty: 3.2, entry_price: 3700.35, exit_price: 3750, stop: 3670, target: 3750, planned_rr: 1.7, rr_at_fill: 1.66, risk_usd: 100,
    exit_reason: why, gross_pnl: net + 8, execution_cost: 6, commission: 0, swap: 2, net_pnl: net, r_multiple: net / 100, balance_after: 10000 + net,
  });
  const report = {
    summary, return_pct: 0.6,
    equity_curve: [{ at: "2026-11-01T00:00:00+00:00", equity: 10000 }, { at: "2026-11-02T15:00:00+00:00", equity: 9900 }, { at: "2026-11-03T15:00:00+00:00", equity: 10060 }],
    drawdown: { max_usd: 100, max_pct: 1, current_pct: 0, series: [] },
    counts: { decisions: 120, "no signal": 60, "long signals": 40, "short signals": 20, vetoed: 55, approved: 5 },
    vetoes: { "reward:risk below the minimum": 50, "event blackout": 5 }, rejections: {},
    trades: [trade(2, "short", -100, "stop"), trade(3, "long", 160, "target")], open_at_end: null,
    buy_and_hold: { from: 3650, to: 3720, change_pct: 1.92 },
  };
  const run = (id: string, kind: string, result: unknown) => ({
    id, created_at: "2026-12-05T08:00:00+00:00", kind, status: "done", error: null, started_at: null, finished_at: null,
    params: { start: "2026-11-01", end: "2026-11-30", signal: "h4_structure", starting_balance: 10000, settings: {}, changed: [], costs: {} },
    headline: kind === "rules" ? { trades: 2, return_pct: 0.6, max_drawdown_pct: 1 } : { changed: 1, decisions: 2, original_return_pct: 0, replayed_return_pct: 0.6 },
    result,
  });
  const notes = ["Directions come from a mechanical rule, not from the AI analysts or Claude, which cannot be replayed honestly on past dates."];
  const overview = {
    runs: [run("11111111-1111-1111-1111-111111111111", "rules", null), run("22222222-2222-2222-2222-222222222222", "replay", null)],
    coverage: {
      provider: "twelvedata", H1: { bars: 5000, first: "2026-03-01T00:00:00+00:00", last: "2026-12-04T00:00:00+00:00" },
      H4: { bars: 5000, first: "2023-09-01T00:00:00+00:00", last: "2026-12-04T00:00:00+00:00" },
      events: { count: 40, first: "2026-10-01T00:00:00+00:00", last: "2026-12-20T00:00:00+00:00" },
      decisions: { count: 2, first: "2026-12-03T00:00:00+00:00", last: "2026-12-04T00:00:00+00:00" },
      rules_earliest_start: "2026-03-01T00:00:00+00:00", history_loaded_at: null, history_bars_per_request: 5000, history_last: null,
    },
    options: {
      signals: [{ key: "h4_structure", description: "H4 market structure" }, { key: "ema_trend", description: "EMA trend" }],
      rules_settings: [{ key: "risk_min_rr", label: "Minimum reward:risk", help: "", kind: "number", min: 1, max: 5, unit: ": 1", choices: [], value: 1.5 }],
      replay_settings: [{ key: "risk_min_rr", label: "Minimum reward:risk", help: "", kind: "number", min: 1, max: 5, unit: ": 1", choices: [], value: 1.5 }],
      costs: { paper_spread_usd: 0.35, paper_slippage_usd: 0.1, paper_swap_long_per_oz: 0.4, paper_swap_short_per_oz: 0.1 },
      starting_balance: 10000, current: {},
    },
  };

  test("a rules result shows the honesty notes, the counts and the trades", async ({ page }) => {
    await page.route("**/api/hq/backtests", (r) => r.fulfill({ json: overview }));
    await page.route("**/api/hq/backtests/1111*", (r) => r.fulfill({ json: run("11111111-1111-1111-1111-111111111111", "rules", {
      ...report, period: { start: "2026-11-01T00:00:00+00:00", end: "2026-11-30T23:59:59+00:00" },
      signal: { key: "h4_structure", description: "H4 market structure" }, warnings: ["High-impact events are stored only from 2026-10-01: the event blackout could not be applied before then."], notes,
    }) }));
    await page.goto("/backtest");
    const res = page.getByTestId("bt-rules-result");
    await expect(res.getByTestId("bt-notes")).toContainText("not from the AI analysts or Claude");
    await expect(res).toContainText("event blackout could not be applied");
    await expect(res.getByTestId("bt-kpis")).toContainText("+0.60%");
    await expect(res).toContainText("gold itself moved ▲ +1.92%");
    await expect(res.getByTestId("bt-trade-table")).toContainText("▼ short");
    await expect(res.getByTestId("bt-trade-table")).toContainText("target");
    await expect(res).toContainText("reward:risk below the minimum");
    await expect(page.getByTestId("bt-equity")).toBeVisible();
  });

  test("a replay shows original and changed decisions side by side", async ({ page }) => {
    await page.route("**/api/hq/backtests", (r) => r.fulfill({ json: overview }));
    await page.route("**/api/hq/backtests/1111*", (r) => r.fulfill({ json: run("11111111-1111-1111-1111-111111111111", "rules", null) }));
    await page.route("**/api/hq/backtests/2222*", (r) => r.fulfill({ json: run("22222222-2222-2222-2222-222222222222", "replay", {
      decisions: [
        { id: "a", at: "2026-12-03T10:00:00+00:00", original: "NO_TRADE", replayed: "BUY", changed: true, why: "" },
        { id: "b", at: "2026-12-04T10:00:00+00:00", original: "NEUTRAL_WAIT", replayed: "NEUTRAL_WAIT", changed: false, why: "" },
      ],
      changed: 1, could_not_replay: 0, original: { ...report, summary: { ...summary, trades: 0 }, return_pct: 0, trades: [] }, replayed: report,
      period: { start: "2026-12-01T00:00:00+00:00", end: "2026-12-05T00:00:00+00:00" }, overrides: { risk_min_rr: 1.2 }, warnings: [],
      notes: ["The analysts' and Claude's judgements are the real stored ones; only the settings change."],
    }) }));
    await page.goto("/backtest");
    await page.getByRole("button", { name: /Show backtest/ }).nth(1).click();
    const res = page.getByTestId("bt-replay-result");
    await expect(res).toContainText("risk_min_rr = 1.2");
    await expect(res).toContainText("1 decision(s) would have been different");
    await expect(res.getByTestId("bt-decisions")).toContainText("changed");
    await expect(res.getByTestId("bt-replayed")).toContainText("+0.60%");
    await page.getByRole("tab", { name: "Decision replay" }).click();
    await expect(page.getByTestId("form-replay")).toContainText("Minimum reward:risk");
  });
});
