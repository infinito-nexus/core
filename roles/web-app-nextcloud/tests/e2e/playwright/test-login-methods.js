const { test, expect } = require("@playwright/test");
const { gotoOnion, normalizeBaseUrl, requireDotenvValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const loginFormOffered =
  process.env.LOGIN_METHOD_NATIVE_ENABLED === "true" || process.env.LOGIN_METHOD_LDAP_ENABLED === "true";
const passkeyOffered = process.env.LOGIN_METHOD_PASSKEY_ENABLED === "true";

exports.register = function (shared) {
  test("login methods: with SSO on the sign-in page offers only the enabled entries", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    const keycloakAuth = `${normalizeBaseUrl(requireDotenvValue(process.env.OIDC_ISSUER_URL, "OIDC_ISSUER_URL"))}/protocol/openid-connect/auth`;
    await gotoOnion(page, new URL("login", shared.env.nextcloudBaseUrl).toString());
    if (page.url().includes(keycloakAuth)) {
      expect(
        loginFormOffered || passkeyOffered,
        "oidc_login_auto_redirect hands /login to Keycloak only while SSO is the single sign-in entry",
      ).toBe(false);
      return;
    }
    await expect(
      page.locator("#alternative-logins a, #alternative-logins button").first(),
      "expected the SSO entry on the Nextcloud sign-in page",
    ).toBeVisible({ timeout: resolveTimeout(60_000) });
    await expect(page.getByRole("textbox", { name: shared.env.nextcloudUsernameFieldPattern })).toHaveCount(loginFormOffered ? 1 : 0);
    await expect(page.getByRole("button", { name: /log in with a device/i })).toHaveCount(passkeyOffered ? 1 : 0);
  });

  test("login methods: the local administrator signs in through /login?noredir=1&direct=1 with SSO on", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    await shared.loginAsLocalAdministrator(page);
  });
};
