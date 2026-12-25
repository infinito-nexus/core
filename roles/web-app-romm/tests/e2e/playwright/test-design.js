const { test, expect } = require("@playwright/test");

const { assertDesignTokens, assertReadable, assertToken } = require("./design");
const { decodeDotenvQuotedValue, gotoOnion } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const title = decodeDotenvQuotedValue(process.env.DESIGN_TITLE);
const faviconUrl = decodeDotenvQuotedValue(process.env.DESIGN_FAVICON_URL);

exports.register = function (shared) {
  const { env } = shared;

  test("design: the library follows the platform's colors", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await shared.signIn(page, shared.administrator);
    await assertToken(page, "body", "background-color", "--design-surface-1", "library");
    await assertDesignTokens(page, "romm");
    await assertReadable(page, [shared.ACCOUNT_MENU], "library");
  });

  test("design: title and icon of the platform reach the page", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await gotoOnion(page, `${env.baseUrl}/login?bypass_autologin=true`);
    await expect(page.locator(shared.PASSWORD)).toBeVisible({ timeout: resolveTimeout(30_000) });
    if (title) await expect(page).toHaveTitle(new RegExp(`${title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`));
    if (faviconUrl) {
      await expect(page.locator("link[rel='icon']").first()).toHaveAttribute("href", faviconUrl);
      expect((await page.request.get(faviconUrl)).status(), `${faviconUrl} must be served`).toBe(200);
    }
  });
};
