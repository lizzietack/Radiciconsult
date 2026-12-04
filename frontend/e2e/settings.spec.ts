import { expect, test } from "@playwright/test";

test.describe("settings against the real stack", () => {
  test("shows real values; a change is saved, recorded and reset; fixed settings cannot be written", async ({ page, request, baseURL }) => {
    const origin = { origin: new URL(baseURL!).origin };
    const r = await request.get("/api/hq/settings");
    expect(r.status()).toBe(200);
    const body = await r.json();
    expect(body.fixed.safety.trading_mode).toBe("paper");
    expect(JSON.stringify(body)).not.toMatch(/sk-|api_key"\s*:\s*"/i);
    const item = body.groups.flatMap((g: { items: { key: string; value: number }[] }) => g.items).find((i: { key: string }) => i.key === "risk_min_rr");

    expect((await request.put("/api/hq/settings/trading_mode", { data: { value: "live" }, headers: origin })).status()).toBe(404);
    expect((await request.put("/api/hq/settings/risk_min_rr", { data: { value: 50 }, headers: origin })).status()).toBe(422);
    expect((await request.put("/api/hq/settings/risk_min_rr", { data: { value: 2 } })).status()).toBe(403);

    const put = await request.put("/api/hq/settings/risk_min_rr", { data: { value: item.value === 2 ? 2.5 : 2 }, headers: origin });
    expect(put.status()).toBe(200);
    expect((await put.json()).changed).toBe(true);
    await page.goto("/settings");
    await expect(page.getByTestId("setting-risk_min_rr")).toContainText("changed");
    await expect(page.getByTestId("settings-history")).toContainText("Minimum reward:risk");
    await expect(page.getByTestId("settings-safety")).toContainText("PAPER");
    await expect(page.getByTestId("settings-keys")).toContainText(/set|not set/);

    const reset = await request.put("/api/hq/settings/risk_min_rr", { data: { reset: true }, headers: origin });
    expect(reset.status()).toBe(200);
    expect((await reset.json()).changed).toBe(false);
    await expect(page.locator("main")).not.toContainText(/lorem|sample data|placeholder value/i);
  });
});

test.describe("rendering with mocked API responses (UI only, not data integration)", () => {
  test("editing a value shows the backend's refusal, then saves", async ({ page }) => {
    const item = (key: string, label: string, value: unknown, extra = {}) => ({
      key, group: "risk", label, help: "", kind: "number", min: 1, max: 5, unit: ": 1", choices: [], value, default: 1.5, changed: false, ...extra,
    });
    await page.route(/\/api\/hq\/settings$/, (r) => r.fulfill({ json: {
      groups: [{ key: "risk", label: "Risk limits", items: [
        item("risk_min_rr", "Minimum reward:risk", 1.5),
        item("risk_officer_can_veto", "Risk Officer can veto", true, { kind: "bool", default: true }),
      ] }],
      fixed: {
        safety: { trading_mode: "paper", broker_execution: "not available in this release" },
        data: { market_data_provider: "twelvedata", data_sync_enabled: true, twelvedata_symbols: ["XAUUSD"], keys_set: { twelvedata: true, openai: false } },
        models: { claude_judge_enabled: true, claude_judge_model: "judge-model", claude_judge_effort: "high", analyst_team_enabled: true, analyst_model: "openai", strategist_model: "openai", role_models: {}, llm_fallback_models: ["local-default"], cloud_llm_enabled: true },
        schedules: { analysis_interval_minutes: 60, paper_trading_enabled: true, prediction_scoring_enabled: true, alerts_enabled: true, display_timezone: "Africa/Accra" },
        paper_account: { starting_balance: 10000, min_qty_oz: 0.01 },
      },
      history: [{ id: "h1", changed_at: "2026-12-04T10:00:00+00:00", key: "risk_min_rr", label: "Minimum reward:risk", old: 1.5, new: 2, action: "set", source: "dashboard" }],
    } }));
    const puts: unknown[] = [];
    await page.route(/\/api\/hq\/settings\/risk_min_rr$/, (r) => {
      const b = r.request().postDataJSON();
      puts.push(b);
      return b.value > 5
        ? r.fulfill({ status: 422, json: { detail: "Minimum reward:risk must be between 1 and 5" } })
        : r.fulfill({ json: { ...b, changed: true } });
    });
    await page.goto("/settings");
    await expect(page.getByTestId("settings-history")).toContainText("1.5");
    await expect(page.getByTestId("settings-keys")).toContainText("not set");
    await expect(page.getByTestId("settings-models")).toContainText("judge-model · effort high");
    const row = page.getByTestId("setting-risk_min_rr");
    await row.getByRole("spinbutton").fill("9");
    await row.getByRole("button", { name: "Save" }).click();
    await expect(row).toContainText("must be between 1 and 5");
    await row.getByRole("spinbutton").fill("2");
    await row.getByRole("button", { name: "Save" }).click();
    await expect(row).toContainText("Saved");
    expect(puts).toEqual([{ value: 9 }, { value: 2 }]);
  });
});
