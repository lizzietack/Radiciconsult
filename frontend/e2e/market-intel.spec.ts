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
    await page.goto("/gold");
    await expect(page.getByTestId("panel-judge")).toContainText(/not configured|No judgement yet|BULLISH|BEARISH|NEUTRAL|NO TRADE|turned off/);
  });

  test("proxy forwards only allow-listed read paths", async ({ request }) => {
    expect((await request.get("/api/hq/providers")).status()).toBe(200);
    expect((await request.get("/api/hq/system/workers")).status()).toBe(404);
    expect((await request.get("/api/hq/../../health/live")).status()).toBe(404);
    expect((await request.post("/api/hq/providers")).status()).toBe(405);
  });

  test("analyst team and model pages show the real configuration", async ({ page, request }) => {
    expect((await request.get("/api/hq/analysis/XAUUSD/latest")).status()).toBe(200);
    expect((await request.post("/api/hq/analysis/XAUUSD")).status()).toBe(405); // the browser cannot start runs
    await page.goto("/analysts");
    await expect(page.getByTestId("planned")).toHaveCount(0);
    await expect(page.locator("main")).toContainText(/No analyst run yet|Latest run/);
    await page.goto("/models");
    const roles = page.getByTestId("role-models");
    for (const t of ["Technical Analyst", "Risk Management Officer", "Chief Market Strategist"]) await expect(roles).toContainText(t);
    await expect(page.getByTestId("registry")).toContainText("local-default");
    await expect(page.getByTestId("registry")).toContainText("openai-compatible-example");
  });

  test("proxy responses never contain the API key", async ({ request }) => {
    test.skip(!KEY, "set E2E_FORBIDDEN_SECRET");
    for (const p of ["providers", "market/quotes", "news?limit=5", "llm/models", "analysis/XAUUSD/latest"]) {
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

  test("a stored analyst run renders reports, evidence and the risk engine", async ({ page }) => {
    const ts = new Date().toISOString();
    const cite = (id: string, est = false) => ({ evidence_id: id, statement: `fact ${id}`, source: "src", observed_at: ts, is_estimate: est, why: `because ${id}` });
    const rep = (role: string, bias: string, extra: Record<string, unknown> = {}) => ({
      id: role, role, status: bias === "withdrawn" ? "withdrawn" : "ok", bias, confidence: 60, timeframe: "H4", horizon: "3d",
      summary: `${role} summary`, supporting_evidence: [cite("tech:H4:rsi14")], opposing_evidence: [cite("liq:H4:fvg1", true)],
      evidence_ids: [], key_levels: [{ price: 4000, kind: "support", note: "" }], expected_conditions: "", invalidation: "close below 3990",
      hypotheses: [], data_sources: [], extra, model_id: "local-default", served_model: "mistral-nemo:latest", attempts: 1,
      error: bias === "withdrawn" ? "local-default: unavailable: connection refused" : null, created_at: ts });
    const roles = [["technical", "Technical Analyst"], ["news", "News Intelligence Analyst"], ["risk", "Risk Management Officer"], ["strategist", "Chief Market Strategist"]];
    await page.route("**/api/hq/analysis/XAUUSD/latest", (r) => r.fulfill({ json: {
      team: { enabled: true, interval_minutes: 60, max_minutes: 90, cloud_llm_enabled: false, fallbacks: [],
        roles: roles.map(([role, title]) => ({ role, title, model_id: "local-default", model: "mistral-nemo:latest", local: true, usable: true, problem: null })) },
      run: { id: "r1", instrument: "XAUUSD", started_at: ts, finished_at: ts, status: "degraded", trigger: "scheduled", error: null, evidence_count: 88,
        tally: { counts: { bullish: 1, bearish: 0, neutral: 0, withdrawn: 1 } },
        risk: { price: 4010, risk_status: "veto_conditions_present", stop_distance: 22.5, long: { rr: 1.2 }, short: { rr: 0.8 }, position_oz: 4.44,
          hours_to_next_high_impact: 1.5, veto_conditions: ["high-impact event in 1.5 h (blackout 2 h)"] },
        usage: { calls: 9, tokens_in: 20000, tokens_out: 3000, seconds: 600, est_cost_usd: 0, failures: 1 }, judge_verdict: null,
        reports: [rep("technical", "bullish"), rep("news", "withdrawn"), rep("risk", "neutral", { assessment: "caution" }),
          rep("strategist", "neutral", { consensus_strength: "weak", disagreements: [{ roles: ["technical", "news"], topic: "event risk", evidence_ids: [] }], challenges: [] })] },
    } }));
    await page.goto("/analysts");
    const tech = page.getByTestId("report-technical");
    await expect(tech).toContainText("bullish · 60%");
    await expect(tech).toContainText("mistral-nemo:latest");
    await tech.getByRole("button", { name: /Evidence/ }).click();
    await expect(tech).toContainText("[tech:H4:rsi14] fact tech:H4:rsi14");
    await expect(tech).toContainText("estimate");
    await expect(page.getByTestId("report-news")).toContainText("connection refused");
    await expect(page.getByTestId("report-strategist")).toContainText("technical vs news: event risk");
    await expect(page.getByTestId("risk-engine")).toContainText("veto conditions present");
    await expect(page.getByTestId("risk-engine")).toContainText("blackout 2 h");
    await expect(page.getByTestId("run-summary")).toContainText("9 (1 failed)");
  });

  test("a stored Claude verdict is rendered with its reasoning", async ({ page }) => {
    const ts = new Date().toISOString();
    await page.route("**/api/hq/judge/XAUUSD/latest", (r) => r.fulfill({ json: {
      judge: { configured: true, enabled: true, model: "claude-opus-5-5", effort: "high", interval_minutes: 60, calls_today: 3, max_calls_per_day: 24 },
      verdict: { id: "v1", instrument: "XAUUSD", created_at: ts, status: "ok", direction: "BEARISH", confidence: 58,
        verdict: { summary: "Rising real yields weigh on gold.", horizon: "3d", key_drivers: ["DFII10 up"], risks: ["NFP Friday"],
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
    await expect(card).toContainText("3 days · checked against the market");
  });
});
