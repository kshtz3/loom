import { expect, test } from "@playwright/test";

test.describe("Loom Browser Command Dashboard (16.2)", () => {
  test("loads Command Dashboard without desktop-only IDE menubar and zero overflow", async ({ page }) => {
    await page.goto("/");
    await expect(page).toHaveTitle("Loom");
    await expect(page.locator(".wb-menubar")).toHaveCount(0);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
    expect(overflow).toBe(false);
  });

  test("navigates across the 4 Supervisor Surfaces cleanly", async ({ page }) => {
    for (const hash of ["#/command", "#/projects", "#/approvals", "#/governance"]) {
      await page.goto(`/${hash}`);
      await expect(page.locator("header.wb-titlebar")).toBeVisible();
      await expect(page.locator("footer.wb-statusbar")).toBeVisible();
    }
  });

  test("serves the Loom Nano Banana favicon cleanly", async ({ request }) => {
    const res = await request.get("/favicon.png");
    expect(res.status()).toBe(200);
    expect(res.headers()["content-type"]).toContain("image/png");
  });
});
