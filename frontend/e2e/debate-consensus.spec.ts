import { expect, test } from "@playwright/test";

test.describe("debate room and consensus centre against the real stack", () => {
  test("pages render the real state, and the browser cannot start runs", async ({ page, request }) => {
    expect((await request.get("/api/hq/consensus/XAUUSD/latest")).status()).toBe(200);
    expect((await request.get("/api/hq/consensus/XAUUSD/history?limit=5")).status()).toBe(200);
    expect((await request.post("/api/hq/consensus/XAUUSD/latest")).status()).toBe(405);
    expect((await request.get("/api/hq/consensus/XAUUSD/other")).status()).toBe(404);
    for (const path of ["/debate", "/consensus"]) {
      await page.goto(path);
      await expect(page.getByTestId("planned")).toHaveCount(0);
      await expect(page.locator("main")).not.toContainText(/lorem|sample data|placeholder/i);
    }
    await page.goto("/consensus");
    await expect(page.locator("main")).toContainText(/No decision yet|Decision/);
  });
});

test.describe("rendering with mocked API responses (UI only, not data integration)", () => {
  const ts = new Date().toISOString();
  const cite = (id: string) => ({ evidence_id: id, statement: `fact ${id}`, source: "src", observed_at: ts, is_estimate: false, why: "w" });
  const rep = (role: string, bias: string, stage = "original", extra: Record<string, unknown> = {}) => ({
    id: `${role}-${stage}`, role, stage, status: bias === "withdrawn" ? "withdrawn" : "ok", bias, confidence: 60, timeframe: "H4",
    horizon: "1-3 days", summary: `${role} ${stage}`, supporting_evidence: [cite("tech:H4:ema50")], opposing_evidence: [],
    evidence_ids: ["tech:H4:ema50"], key_levels: [], expected_conditions: "", invalidation: "", hypotheses: [], data_sources: [],
    extra, model_id: "openai", served_model: "gpt-5-mini", attempts: 1, error: null, created_at: ts });
  const votes = [
    { role: "technical", report_id: "t", stage: "revised", original_direction: "bullish", direction: "neutral", confidence: 45,
      components: { accuracy: 0.5, calibration: 1, evidence: 0.67, freshness: 1, timeframe: 1, outcomes_recorded: 0, shared_facts: ["tech:H4:ema50"] }, weight: 0.333 },
    { role: "intermarket", report_id: "i", stage: "revised", original_direction: "bearish", direction: "withdrawn", confidence: null,
      components: { excluded: "withdrew after the debate" }, weight: 0 },
    { role: "quant", report_id: "q", stage: "original", original_direction: "bullish", direction: "bullish", confidence: 70,
      components: { accuracy: 0.5, calibration: 1, evidence: 1, freshness: 0.75, timeframe: 1, outcomes_recorded: 0, shared_facts: [] }, weight: 0.375 },
  ];
  const consensus = {
    id: "11111111-1111-1111-1111-111111111111", run_id: "r1", instrument: "XAUUSD", created_at: ts,
    decision: "NO_TRADE", pre_veto_decision: "BUY", vote_decision: "BUY", judge_direction: "BULLISH", judge_confidence: 64,
    bullish_pct: 52.94, bearish_pct: 0, neutral_pct: 47.06, voters: 2, withdrawn: 1, weighted_score: 0.31, weighted_confidence: 58,
    disagreement: 0.5, risk_status: "vetoed", approved: false, veto_reasons: ["long reward:risk 0.45 is below the minimum 1.5"],
    no_trade_reasons: [], reasoning: ["Claude's verdict is BULLISH at 64%; the weighted vote is +0.31.", "Risk veto: long reward:risk 0.45 is below the minimum 1.5."],
    trade_plan: { side: "long", entry: 3740, stop: 3685.3, target: 3765, reward_risk: 0.45, stop_distance: 54.7, position_oz: 1.83,
      risk_usd: 100, notional_usd: 6844, invalidation: "Close below 3,636", horizon: "1-3 days" },
    config: { min_rr: 1.5, event_blackout_hours: 2, min_data_quality: "valid", min_voters: 4, max_disagreement: 0.75 },
    context: {}, votes,
  };
  const run = {
    id: "22222222-2222-2222-2222-222222222222", instrument: "XAUUSD", started_at: ts, finished_at: ts, status: "completed", trigger: "scheduled",
    risk: {}, tally: { counts: { bullish: 2, bearish: 1, neutral: 0, withdrawn: 0 } }, error: null, evidence_count: 100,
    usage: { calls: 20, tokens_in: 1, tokens_out: 1, seconds: 60, est_cost_usd: 0.07, failures: 0 }, judge_verdict: null,
    reports: [rep("technical", "bullish"), rep("intermarket", "bearish"), rep("quant", "bullish"), rep("risk", "neutral", "original", { assessment: "caution" }),
      rep("strategist", "neutral", "original", { disagreements: [{ roles: ["technical", "intermarket"], topic: "real yields vs structure", evidence_ids: [] }] })],
    revised: [rep("technical", "neutral", "revised", { decision: "revise", change_reason: "real yields outweigh the breakout" }),
      rep("intermarket", "withdrawn", "revised", { decision: "withdraw", change_reason: "correlation too unstable" })],
    debate: { held: true, reason: "1 disagreement(s): real yields vs structure", rounds: 2, stopped_because: "no open challenges", tokens: 21000,
      turns: [{ role: "risk", round: 1, ok: false, tokens: 0, error: "openai: timeout" }],
      reassessment: [{ role: "quant", ok: false, error: "time budget used up: original stands" }] },
    debate_messages: [
      { seq: 1, round: 1, speaker_role: "intermarket", target_role: "technical", stance: "challenge", claim: "Rising real yields undercut the breakout.",
        evidence_ids: ["macro:DFII10"], served_model: "gpt-5-mini", created_at: ts },
      { seq: 2, round: 2, speaker_role: "technical", target_role: "intermarket", stance: "concession", claim: "Fair: the yield move matters more.",
        evidence_ids: ["tech:H4:ema50"], served_model: "gpt-5-mini", created_at: ts },
    ],
    consensus,
  };

  test("the debate room shows the conversation, cited facts and changed positions", async ({ page }) => {
    await page.route("**/api/hq/consensus/XAUUSD/latest", (r) => r.fulfill({ json: { consensus, run } }));
    await page.route(`**/api/hq/analysis/runs/${run.id}`, (r) => r.fulfill({ json: { ...run,
      evidence: { facts: [{ id: "macro:DFII10", statement: "10-year real yield 2.88%, up 0.10" }, { id: "tech:H4:ema50", statement: "H4 price above EMA50" }] } } }));
    await page.goto("/debate");
    await expect(page.getByTestId("debate-summary")).toContainText("no open challenges");
    await expect(page.getByTestId("debate-summary")).toContainText("did not answer: openai: timeout");
    const msgs = page.getByTestId("debate-message");
    await expect(msgs).toHaveCount(2);
    await expect(msgs.first()).toContainText("Intermarket Analyst");
    await expect(msgs.first()).toContainText("challenge");
    await expect(msgs.first()).toContainText("[macro:DFII10] 10-year real yield 2.88%, up 0.10");
    await expect(page.getByTestId("positions")).toContainText("bullish 60% → neutral 60% (revise)");
    await expect(page.getByTestId("positions")).toContainText("(withdraw)");
    await expect(page.getByTestId("reassessment")).toContainText("real yields outweigh the breakout");
    await expect(page.getByTestId("reassessment")).toContainText("Quantitative Analyst did not reassess, so its original view stands: time budget used up");
    await expect(page.getByTestId("positions")).toContainText("(not reassessed)");
    await expect(page.getByTestId("final-vote")).toContainText("NO TRADE");
  });

  test("the consensus centre shows a vetoed proposal, the weights and reproducibility", async ({ page }) => {
    await page.route("**/api/hq/consensus/XAUUSD/latest", (r) => r.fulfill({ json: { consensus, run } }));
    await page.route("**/api/hq/consensus/XAUUSD/history*", (r) => r.fulfill({ json: [
      { id: "a", run_id: "r1", created_at: ts, decision: "NO_TRADE", pre_veto_decision: "BUY", judge_direction: "BULLISH", weighted_score: 0.31, disagreement: 0.5, risk_status: "vetoed", changed: true },
      { id: "b", run_id: "r0", created_at: ts, decision: "NEUTRAL_WAIT", pre_veto_decision: "NEUTRAL_WAIT", judge_direction: "NEUTRAL", weighted_score: 0.05, disagreement: 0.3, risk_status: "not_applicable", changed: false },
    ] }));
    await page.route(`**/api/hq/consensus/verify/${consensus.id}`, (r) => r.fulfill({ json: { consensus_id: consensus.id, reproducible: true, differences: [] } }));
    await page.goto("/consensus");
    const d = page.getByTestId("decision");
    await expect(d).toContainText("NO TRADE");
    await expect(d).toContainText("Proposed BUY, vetoed by the risk rules.");
    await expect(d).toContainText("BULLISH · 64%");
    await expect(d).toContainText("identical");
    await expect(page.getByTestId("trade-plan")).toContainText("LONG · vetoed: not an approved opportunity");
    await expect(page.getByTestId("risk-assessment")).toContainText("Veto: long reward:risk 0.45 is below the minimum 1.5");
    await expect(page.getByTestId("vote-share")).toContainText("bullish 53%");
    const v = page.getByTestId("votes");
    await expect(v).toContainText("not counted: withdrew after the debate");
    await expect(v).toContainText("neutral (revised)");
    await expect(v).toContainText("withdrawn (withdrew)");
    await expect(page.getByTestId("history")).toContainText("changed");
  });
});
