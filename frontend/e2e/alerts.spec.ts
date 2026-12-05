import { expect, test } from "@playwright/test";

test.describe("alerts against the real stack", () => {
  test("feed and rules are served; only allowlisted same-origin writes pass the proxy", async ({ page, request, baseURL }) => {
    const origin = { origin: new URL(baseURL!).origin };
    const f = await request.get("/api/hq/alerts?limit=5");
    expect(f.status()).toBe(200);
    expect(typeof (await f.json()).unread).toBe("number");
    const rules = await (await request.get("/api/hq/alerts/rules")).json();
    expect(rules.rules.map((r: { key: string }) => r.key)).toEqual([
      "economic_event", "breaking_news", "price_move", "structure_change", "consensus_change", "high_disagreement", "invalidated", "data_feed", "paper_trade",
    ]);
    expect(rules.channels.find((c: { name: string }) => c.name === "telegram").status).toBe("not set up");

    // Writes: wrong origin, wrong path or method, invalid value.
    expect((await request.put("/api/hq/alerts/rules/price_move", { data: { enabled: false } })).status()).toBe(403);
    expect((await request.put("/api/hq/alerts/rules/price_move", { data: { enabled: false }, headers: { origin: "https://evil.example" } })).status()).toBe(403);
    expect((await request.post("/api/hq/paper/account", { headers: origin })).status()).toBe(405);
    expect((await request.put("/api/hq/alerts/rules/price_move", { data: { threshold_pct: 0 }, headers: origin })).status()).toBe(422);
    expect((await request.put("/api/hq/alerts/rules/nope", { data: {}, headers: origin })).status()).toBe(404);

    // A real change, then put it back.
    const before = rules.rules.find((r: { key: string }) => r.key === "price_move").settings.threshold_pct;
    const ok = await request.put("/api/hq/alerts/rules/price_move", { data: { threshold_pct: 0.75 }, headers: origin });
    expect(ok.status()).toBe(200);
    expect((await ok.json()).settings.threshold_pct).toBe(0.75);
    expect((await request.put("/api/hq/alerts/rules/price_move", { data: { threshold_pct: before }, headers: origin })).status()).toBe(200);

    await page.goto("/alerts");
    await expect(page.getByTestId("alerts-rules")).toContainText("Significant XAUUSD moves");
    await expect(page.getByTestId("alerts-channels")).toContainText("Dashboard");
    await expect(page.getByTestId("alert-bell")).toBeVisible();
    await expect(page.locator("main")).not.toContainText(/lorem|sample data|placeholder value/i);
  });
});

test.describe("rendering with mocked API responses (UI only, not data integration)", () => {
  const item = (id: string, severity: string, title: string, unread: boolean, rule = "price_move", rule_label = "Significant XAUUSD moves") => ({
    id, created_at: "2026-12-04T10:00:00+00:00", occurred_at: "2026-12-04T09:59:00+00:00", rule, rule_label, severity,
    instrument: "XAUUSD", title, body: "3630.00 → 3650.00 (+20.00), 5-minute closes.", link: "/gold", payload: {}, unread,
  });
  const feed = {
    unread: 2, read_through: null, enabled: true,
    items: [
      item("1", "critical", "Claude's bullish call is invalidated: 3601.20 closed below 3605.00", true, "invalidated", "Invalidated trading hypotheses"),
      item("2", "warning", "XAUUSD up 0.55% in 60 min", true),
      item("3", "info", "Paper long 2.50 oz opened at 3640.30", false, "paper_trade", "Paper trade entries and exits"),
    ],
  };

  test("bell shows the unread count and the latest alerts; marking read posts to the backend", async ({ page }) => {
    let posted = false;
    await page.route(/\/api\/hq\/alerts\?limit=8$/, (r) => r.fulfill({ json: posted ? { ...feed, unread: 0, items: feed.items.map((i) => ({ ...i, unread: false })) } : feed }));
    await page.route("**/api/hq/alerts/read", (r) => { posted = r.request().method() === "POST"; return r.fulfill({ json: { read_through: "2026-12-04T10:01:00+00:00" } }); });
    await page.goto("/");
    await expect(page.getByTestId("alert-count")).toHaveText("2");
    await page.getByRole("button", { name: "Alerts, 2 unread" }).click();
    const dd = page.getByTestId("alert-dropdown");
    await expect(dd).toContainText("invalidated: 3601.20 closed below 3605.00");
    await expect(dd).toContainText("Paper trade entries and exits");
    await dd.getByRole("button", { name: "Mark all read" }).click();
    await expect(page.getByTestId("alert-count")).toHaveCount(0);
    expect(posted).toBe(true);
  });

  test("alerts page lists history and saves a rule change, showing the backend's refusal", async ({ page }) => {
    const rule = (key: string, label: string, params: Record<string, unknown>, settings: Record<string, unknown>) => ({
      key, label, description: `${label} description`, severity: "warning", settings: { enabled: true, ...settings }, defaults: {}, params,
    });
    await page.route(/\/api\/hq\/alerts\?limit=200/, (r) => r.fulfill({ json: feed }));
    await page.route("**/api/hq/alerts/rules", (r) => r.fulfill({ json: {
      enabled: true,
      channels: [{ name: "dashboard", label: "Dashboard (bell and Alerts page)", status: "active" }, { name: "email", label: "Email", status: "not built" }],
      rules: [
        rule("price_move", "Significant XAUUSD moves", {
          threshold_pct: { kind: "number", label: "Move of at least (%)", min: 0.05, max: 10, choices: [] },
          window_minutes: { kind: "int", label: "Within (minutes)", min: 5, max: 1440, choices: [] },
        }, { threshold_pct: 0.5, window_minutes: 60 }),
        rule("breaking_news", "Breaking geopolitical news", {
          topics: { kind: "list", label: "Topics", min: null, max: null, choices: ["geopolitics", "fed"] },
        }, { topics: ["geopolitics"] }),
      ],
    } }));
    const puts: unknown[] = [];
    await page.route("**/api/hq/alerts/rules/price_move", async (r) => {
      const body = r.request().postDataJSON();
      puts.push(body);
      if (body.threshold_pct > 10) return r.fulfill({ status: 422, json: { detail: "threshold_pct must be between 0.05 and 10" } });
      return r.fulfill({ json: { key: "price_move", settings: { enabled: true, ...body } } });
    });
    await page.goto("/alerts");
    const hist = page.getByTestId("alerts-feed");
    await expect(hist).toContainText("XAUUSD up 0.55% in 60 min");
    await expect(hist).toContainText("3630.00 → 3650.00");
    await expect(hist).toContainText("2 unread");
    await expect(page.getByTestId("alerts-channels")).toContainText("not built");

    const card = page.getByTestId("rule-price_move");
    await card.getByLabel("Move of at least (%)").fill("25");
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card).toContainText("must be between 0.05 and 10");
    await card.getByLabel("Move of at least (%)").fill("0.8");
    await card.getByRole("button", { name: "Save" }).click();
    await expect(card).toContainText("Saved.");
    expect(puts).toEqual([{ threshold_pct: 25, window_minutes: 60 }, { threshold_pct: 0.8, window_minutes: 60 }]);
  });
});
