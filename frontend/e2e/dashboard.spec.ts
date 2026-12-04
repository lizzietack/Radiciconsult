import { expect, test } from "@playwright/test";

test.describe("Phase 5 dashboard against the real stack", () => {
  test("overview, gold and analyst pages show the real state", async ({ page, request }) => {
    const m = await request.get("/api/hq/analysis/XAUUSD/monitor?limit=5");
    expect(m.status()).toBe(200);
    const body = await m.json();
    expect(Array.isArray(body.runs) && "schedule" in body && "today" in body).toBeTruthy();
    expect((await request.post("/api/hq/analysis/XAUUSD/monitor")).status()).toBe(405);

    await page.goto("/");
    await expect(page.getByTestId("panel-decision")).toContainText(/No decision yet|NO TRADE|NEUTRAL WAIT|BUY|SELL/);
    await expect(page.getByTestId("panel-runs")).toContainText(/last run/);
    await expect(page.getByTestId("panel-data-quality")).toContainText(/No data snapshot yet|valid|warning|rejected/);

    await page.goto("/analysts");
    await expect(page.getByTestId("run-history")).toContainText(/No runs yet|Started/);
    await expect(page.getByTestId("schedule")).toContainText(/every|on request only/);
    for (const path of ["/", "/gold", "/analysts"]) {
      await page.goto(path);
      await expect(page.locator("main")).not.toContainText(/lorem|sample data|placeholder value/i);
    }
  });
});

test.describe("rendering with mocked API responses (UI only, not data integration)", () => {
  const ts = "2026-12-04T10:00:00+00:00";
  const pos = (bias: string, confidence: number | null) => ({ bias, confidence, status: bias === "withdrawn" ? "withdrawn" : "ok" });
  const run = (id: string, started: string, extra: Record<string, unknown> = {}) => ({
    id, started_at: started, finished_at: started, minutes: 11.5, status: "completed", trigger: "scheduled", error: null,
    counts: { bullish: 1, bearish: 1, neutral: 5, withdrawn: 0 }, decision: "NO_TRADE", pre_veto_decision: "BUY",
    judge_direction: "BULLISH", judge_confidence: 66, weighted_score: 0.31, risk_status: "vetoed",
    debate: { held: true, rounds: 2, messages: 10, failed_turns: 0, not_reassessed: 0 },
    withdrawn: [], fallbacks: [], usage: { calls: 30, failed_calls: 0, cost_usd: 0.201 },
    positions: {
      technical: { original: pos("bullish", 60), final: pos("neutral", 55), decision: "revise" },
      fundamental: { original: pos("bearish", 70), final: pos("bearish", 60), decision: "maintain" },
      quant: { original: pos("withdrawn", null), final: pos("withdrawn", null), decision: null },
    },
    ...extra,
  });
  const monitor = {
    roles: ["technical", "fundamental", "quant"],
    runs: [
      run("r2", "2026-12-04T10:00:00+00:00", {
        decision: "NEUTRAL_WAIT", pre_veto_decision: "NEUTRAL_WAIT", risk_status: "not_applicable",
        fallbacks: ["technical: local-default"], usage: { calls: 31, failed_calls: 1, cost_usd: 0.198 },
        debate: { held: true, rounds: 2, messages: 9, failed_turns: 1, not_reassessed: 0 },
      }),
      run("r1", "2026-12-04T09:00:00+00:00"),
    ],
    schedule: { interval_minutes: 60, last_scheduled_at: ts, next_estimate: "2026-12-04T11:00:00+00:00", market_open: true },
    today: { since: "2026-12-04T00:00:00+00:00", calls: 61, cost_usd: 0.4, runs: 2 },
  };

  test("monitoring shows positions across runs, decisions, problems and cost", async ({ page }) => {
    await page.route("**/api/hq/analysis/XAUUSD/monitor*", (r) => r.fulfill({ json: monitor }));
    await page.goto("/analysts");
    const grid = page.getByTestId("positions-grid");
    await expect(grid).toContainText("09:00");
    await expect(grid).toContainText("10:00");
    await expect(grid.locator('[title^="neutral 55% (after debate: revise, was bullish)"]')).toHaveCount(2);
    await expect(grid).toContainText("NT"); // r1: no trade
    await expect(grid).toContainText("NW"); // r2: neutral / wait
    const hist = page.getByTestId("run-history");
    await expect(hist).toContainText("NO TRADE (proposed BUY)");
    await expect(hist).toContainText("fallback: technical: local-default");
    await expect(hist).toContainText("1 debate turn(s) failed");
    await expect(hist).toContainText("$0.198");
    await expect(page.getByTestId("today")).toContainText("$0.40");
    await expect(page.getByTestId("schedule")).toContainText("every 60 min");
  });

  test("data quality explains each warning, and the gold chart shows the plan legend", async ({ page }) => {
    await page.route("**/api/hq/market/snapshots/XAUUSD/latest", (r) => r.fulfill({ json: {
      id: "s1", instrument: "XAUUSD", created_at: ts, validation_status: "warning",
      data_quality: { market_open: true, blocking: [], warnings: ["candles_W1:stale"], notes: ["candles_M5:stale", "news:none"],
        inputs: { candles_M5: { freshness: { status: "stale", latest: ts }, validation: "valid", issues: [], bars: 300 },
                  candles_H1: { freshness: { status: "fresh", latest: ts }, validation: "valid", issues: [], bars: 300 } } },
    } }));
    const plan = { side: "long", entry: 3740, stop: 3685.3, target: 3765, reward_risk: 0.45, stop_distance: 54.7, position_oz: 1.83,
      risk_usd: 100, notional_usd: 6844, invalidation: null, horizon: null };
    await page.route("**/api/hq/consensus/XAUUSD/latest", (r) => r.fulfill({ json: { run: null, consensus: {
      id: "c1", run_id: "r1", instrument: "XAUUSD", created_at: ts, decision: "NO_TRADE", pre_veto_decision: "BUY", vote_decision: "BUY",
      judge_direction: "BULLISH", judge_confidence: 66, bullish_pct: 60, bearish_pct: 10, neutral_pct: 30, voters: 7, withdrawn: 0,
      weighted_score: 0.31, weighted_confidence: 60, disagreement: 0.4, risk_status: "vetoed", approved: false,
      veto_reasons: ["long reward:risk 0.45 is below the minimum 1.5"], no_trade_reasons: [], trade_plan: plan, reasoning: [],
      config: null, context: null, votes: [] } } }));
    await page.route("**/api/hq/market/candles/XAUUSD*", (r) => r.fulfill({ json: {
      instrument: "XAUUSD", timeframe: "H1", provider: "twelvedata",
      candles: [0, 1, 2].map((i) => ({ ts: `2026-12-04T0${7 + i}:00:00+00:00`, open: 3730, high: 3745, low: 3725, close: 3740, volume: 0 })),
      freshness: { status: "fresh" }, validation: { status: "valid", issues: [] },
    } }));
    await page.goto("/gold");
    const dq = page.getByTestId("panel-data-quality");
    await expect(dq).toContainText("M5 candles stale (optional, not read by the analysts): noted, does not block a trade");
    await expect(dq).toContainText("W1 candles stale (optional, read by the analysts)");
    await expect(dq).toContainText("no relevant news stored: noted, does not block a trade");
    await expect(dq).toContainText("⚠ W1 candles stale (optional, read by the analysts)");
    await expect(page.getByTestId("panel-decision")).toContainText("Proposed BUY, blocked by the rules.");
    await expect(page.getByTestId("panel-decision")).toContainText("Veto: long reward:risk 0.45");
    await expect(page.getByTestId("chart-legend")).toContainText("latest proposed long entry, stop and target (dashed: not approved)");
    await expect(page.getByTestId("candle-chart")).toBeVisible();
  });
});
