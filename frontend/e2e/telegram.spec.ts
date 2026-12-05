import { expect, test } from "@playwright/test";

test.describe("Telegram against the real stack (no bot token in this environment)", () => {
  test("the panel explains setup; writes are same-origin only and refused without a token", async ({ page, request, baseURL }) => {
    const origin = { origin: new URL(baseURL!).origin };
    const ov = await (await request.get("/api/hq/alerts/channels/telegram")).json();
    expect(ov.token_set).toBe(false);
    expect(JSON.stringify(ov)).not.toMatch(/bot\d+:/);
    expect((await request.put("/api/hq/alerts/channels/telegram", { data: { enabled: true } })).status()).toBe(403);
    expect((await request.post("/api/hq/alerts/channels/telegram/test", { headers: { origin: "https://evil.example" } })).status()).toBe(403);
    const on = await request.put("/api/hq/alerts/channels/telegram", { data: { enabled: true }, headers: origin });
    expect(on.status()).toBe(422);
    expect((await on.json()).detail).toContain("TELEGRAM_BOT_TOKEN");
    expect((await request.post("/api/hq/alerts/channels/telegram/test", { headers: origin })).status()).toBe(422);
    expect((await request.post("/api/hq/alerts/channels/telegram/send", { headers: origin })).status()).toBe(405);
    const rules = await (await request.get("/api/hq/alerts/rules")).json();
    expect(rules.channels.find((c: { name: string }) => c.name === "telegram").status).toBe("not set up");

    await page.goto("/alerts");
    await expect(page.getByTestId("tg-setup")).toContainText("@BotFather");
    await expect(page.getByTestId("tg-panel")).toContainText("not set up");
  });
});

test.describe("Telegram panel with mocked API responses (UI only, not a Telegram integration)", () => {
  const overview = {
    token_set: true, active: false,
    settings: { enabled: false, chat_id: "", chat_name: "", min_severity: "warning", rules: ["price_move", "invalidated"] },
    last_24h: { sent: 3, pending: 0, failed: 1, gave_up: 0 }, last_sent_at: "2026-12-05T09:00:00+00:00",
    last_error: { error: "Too Many Requests", at: "2026-12-05T09:01:00+00:00" }, last_test: null,
    severities: ["info", "warning", "critical"],
    rules: [{ key: "price_move", label: "Significant XAUUSD moves" }, { key: "invalidated", label: "Invalidated trading hypotheses" }, { key: "paper_trade", label: "Paper trade entries and exits" }],
  };

  test("find a chat, choose it, and send a test", async ({ page }) => {
    let state = structuredClone(overview);
    const puts: unknown[] = [];
    await page.route("**/api/hq/alerts/channels/telegram", async (r) => {
      if (r.request().method() === "PUT") {
        const body = r.request().postDataJSON();
        puts.push(body);
        state = { ...state, settings: { ...state.settings, ...body } };
      }
      await r.fulfill({ json: state });
    });
    await page.route("**/api/hq/alerts/channels/telegram/chats", (r) =>
      r.fulfill({ json: { bot: "hq_desk_bot", chats: [{ chat_id: "555", type: "private", name: "Ama (@ama)" }] } }));
    await page.route("**/api/hq/alerts/channels/telegram/test", (r) => r.fulfill({ json: { ok: true, bot: "hq_desk_bot", chat_id: "555", at: "2026-12-05T10:00:00+00:00" } }));
    await page.goto("/alerts");
    const panel = page.getByTestId("tg-panel");
    await expect(panel).toContainText("no chat chosen");
    await expect(panel).toContainText("3 sent");
    await expect(panel).toContainText("Too Many Requests");
    await expect(panel.getByRole("switch", { name: "Telegram on" })).toBeDisabled();
    await panel.getByRole("button", { name: "Find my chat" }).click();
    await expect(page.getByTestId("tg-msg")).toContainText("Found 1 chat(s) for @hq_desk_bot");
    await page.getByTestId("tg-chats").getByRole("button", { name: "Use this chat" }).click();
    await expect(panel).toContainText("Ama (@ama) (555)");
    expect(puts[0]).toEqual({ chat_id: "555", chat_name: "Ama (@ama)" });
    await panel.getByRole("switch", { name: "Telegram on" }).click();
    await expect(panel.getByRole("switch", { name: "Telegram on" })).toBeChecked();
    await expect(page.getByTestId("tg-msg")).toContainText("new alerts will be sent");
    await panel.getByLabel("Paper trade entries and exits").check();
    await panel.getByRole("button", { name: "Save filters" }).click();
    expect(puts.at(-1)).toEqual({ min_severity: "warning", rules: ["price_move", "invalidated", "paper_trade"] });
    await panel.getByRole("button", { name: "Send test message" }).click();
    await expect(page.getByTestId("tg-msg")).toContainText("Test message sent");
  });

  test("a refused test message shows Telegram's reason", async ({ page }) => {
    const state = { ...overview, settings: { ...overview.settings, chat_id: "555", chat_name: "Ama" } };
    await page.route("**/api/hq/alerts/channels/telegram", (r) => r.fulfill({ json: state }));
    await page.route("**/api/hq/alerts/channels/telegram/test", (r) => r.fulfill({ json: { ok: false, error: "Forbidden: bot was blocked by the user" } }));
    await page.goto("/alerts");
    await page.getByTestId("tg-panel").getByRole("button", { name: "Send test message" }).click();
    await expect(page.getByTestId("tg-msg")).toContainText("bot was blocked by the user");
  });
});
