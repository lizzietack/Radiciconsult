import { expect, test } from "@playwright/test";

const SECTIONS = [
  "Overview", "Gold Intelligence", "Live Markets", "AI Analyst Team", "Debate Room", "Consensus Centre",
  "News Intelligence", "Economic Calendar", "Paper Trading", "Performance Analytics", "Model Management", "Settings",
];

test("navigation exposes all twelve sections", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Main" });
  for (const s of SECTIONS) await expect(nav.getByRole("link", { name: s, exact: true })).toBeVisible();
});

test("paper-only mode is always visible", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("mode-badge")).toContainText(/paper trading only/i);
  await expect(page.getByTestId("panel-mode")).toContainText("PAPER");
});

test("overview shows live backend health from the real stack", async ({ page }) => {
  await page.goto("/");
  const platform = page.getByTestId("panel-platform");
  await expect(platform).toContainText("database");
  await expect(platform).toContainText("healthy");
  await expect(platform).not.toContainText("Backend unreachable");
  await expect(page.getByTestId("panel-workers")).toContainText("agents");
  await expect(page.getByTestId("panel-ollama")).toContainText("host.docker.internal:11434");
});

test("unbuilt sections show no fabricated data", async ({ page }) => {
  for (const path of ["/consensus", "/paper", "/debate"]) {
    await page.goto(path);
    await expect(page.getByTestId("planned")).toContainText(/Phase \d/);
  }
});

test("API key is not present in browser-delivered HTML or JS", async ({ page }) => {
  const key = process.env.E2E_FORBIDDEN_SECRET;
  test.skip(!key, "set E2E_FORBIDDEN_SECRET to the API key to run this check");
  const bodies: string[] = [];
  page.on("response", async (r) => {
    const ct = r.headers()["content-type"] ?? "";
    if (ct.includes("javascript") || ct.includes("html")) bodies.push(await r.text().catch(() => ""));
  });
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  expect(bodies.length).toBeGreaterThan(0);
  for (const b of bodies) expect(b.includes(key!)).toBe(false);
});
