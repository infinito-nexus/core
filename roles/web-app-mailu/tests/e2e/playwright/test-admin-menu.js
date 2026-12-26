const { test, expect } = require("@playwright/test");

const { assertReadable } = require("./design");
const { decodeDotenvQuotedValue, gotoOnion } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const SIDEBAR = ".main-sidebar";
const entry = (path) => `${SIDEBAR} .nav-link[href$='/admin${path}']`;
const ADMINISTRATION = ["/announcement", "/admin/list", "/relay", "/antispam/", "/domain"].map(entry);
const ACCOUNT = ["/user/settings", "/token/list", "/client"].map(entry);

/**
 * Args:
 *   signIn: `(page, username, password)`, signs the account in and returns on the webmail.
 */
function register({ signIn }) {
  test("administrator: every entry of the admin menu is readable in light and dark mode", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    skipUnlessServiceEnabled("design");
    const baseUrl = decodeDotenvQuotedValue(process.env.MAILU_BASE_URL).replace(/\/$/, "");
    await signIn(page, decodeDotenvQuotedValue(process.env.ADMIN_USERNAME), decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD));
    await gotoOnion(page, `${baseUrl}/admin`);

    await assertReadable(
      page,
      [...ADMINISTRATION, ...ACCOUNT, `${SIDEBAR} .nav-header`, `${SIDEBAR} .user-panel .info a`, `${SIDEBAR} .brand-text`],
      "admin menu",
    );

    await page.locator(`${SIDEBAR} .nav-link[href$='/sso/logout']`).click({ timeout: resolveTimeout(30_000) });
    await expect(page.locator(entry("/user/settings"))).toHaveCount(0, { timeout: resolveTimeout(30_000) });
  });
}

module.exports = { register };
