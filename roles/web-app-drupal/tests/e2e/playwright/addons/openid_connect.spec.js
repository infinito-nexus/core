const { test, expect } = require("@playwright/test");
const { skipUnlessAddonEnabled } = require("../addon-gating");
const { skipUnlessServiceEnabled } = require("../service-gating");
const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, performKeycloakLoginForm } = require("../personas");
const { ACTION, PROVIDER_BUTTON, SIGNED_IN, base, biber, withSession } = require("../drupal-session");

test.use({ ignoreHTTPSErrors: true });

const issuer = normalizeBaseUrl(process.env.OIDC_ISSUER_URL);
const canonicalDomain = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN);

test("addon openid_connect: the button leads to the configured realm and its callback opens a session", async ({ browser }) => {
  skipUnlessAddonEnabled("openid_connect");
  skipUnlessServiceEnabled("sso");

  await withSession(browser, async (page) => {
    await gotoOnion(page, `${base}/user/login`);
    await page.locator(PROVIDER_BUTTON).click(ACTION);
    await expect
      .poll(() => page.url(), { message: "the button must lead to the configured realm", ...ACTION })
      .toContain(`${issuer}/protocol/openid-connect/auth`);

    const callback = new URL(new URL(page.url()).searchParams.get("redirect_uri"));
    expect(callback.hostname, "Keycloak must send the person back to this site").toBe(canonicalDomain);

    await performKeycloakLoginForm(page, biber.username, biber.password);
    await expect(page.locator(SIGNED_IN), "the callback must open a session").toBeAttached(ACTION);
  });
});
