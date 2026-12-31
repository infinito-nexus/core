const { test, expect } = require("./fixtures/onion-test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");
const { isServiceEnabled, skipUnlessServiceDisabled } = require("./service-gating");

exports.register = function (shared) {
  test("without a sign-in of its own the dashboard offers no account menu", async ({ page }) => {
    skipUnlessServiceDisabled("sso");
    await gotoOnion(page, "/", { waitUntil: "domcontentloaded" });
    await shared.waitForDashboardReady(page);
    await expect(page.locator("nav.menu-header").first()).toBeVisible();
    await expect(page.locator("nav.menu-header").getByRole("button", { name: /account/i })).toHaveCount(0);
  });

  test("every page the dashboard links into its iframe loads there", async ({ page }) => {
    await gotoOnion(page, "/", { waitUntil: "domcontentloaded" });
    await shared.waitForDashboardReady(page);
    await expect
      .poll(async () => (await page.locator('a.iframe-link[href$="/imprint.html"]').count()) > 0, {
        timeout: resolveTimeout(60_000),
        message: "Expected the dashboard to embed the imprint exactly while web-svc-html is bound to it",
      })
      .toBe(isServiceEnabled("legal") && process.env.DASHBOARD_IMPRINT_IFRAME_ENABLED === "true");
    const urls = await page
      .locator("a.iframe-link[href]")
      .evaluateAll((links) => [...new Set(links.map((link) => link.href))]);

    test.setTimeout(resolveTimeout(60_000 * (urls.length + 1)));
    const failures = [];
    for (const url of urls) {
      await gotoOnion(page, `/?iframe=${encodeURIComponent(url)}`, { waitUntil: "domcontentloaded" });
      await shared.expectFrameLoaded(page, url).catch((error) => failures.push(error.message));
    }
    expect(failures, failures.join("\n")).toEqual([]);
  });
};
