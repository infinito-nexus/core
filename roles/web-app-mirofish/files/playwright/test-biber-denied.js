const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, performKeycloakLoginForm } = require("./personas");

const baseUrl = normalizeBaseUrl(process.env.APP_BASE_URL || "");
const oidcIssuerUrl = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");
const biberUsername = decodeDotenvQuotedValue(process.env.BIBER_USERNAME || "");
const biberPassword = decodeDotenvQuotedValue(process.env.BIBER_PASSWORD || "");

test.use({ ignoreHTTPSErrors: true });

test("biber: outside administrator and mirofish-user, the gate answers 403 after the Keycloak login", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  expect(baseUrl, "APP_BASE_URL must be set").toBeTruthy();
  expect(oidcIssuerUrl, "OIDC_ISSUER_URL must be set").toBeTruthy();
  expect(biberUsername, "BIBER_USERNAME must be set").toBeTruthy();
  expect(biberPassword, "BIBER_PASSWORD must be set").toBeTruthy();

  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const page = await context.newPage();
    const callback = page.waitForResponse((res) => res.url().includes("/oauth2/callback"), {
      timeout: resolveTimeout(60_000),
    });

    await gotoOnion(page, `${baseUrl}/`);
    await expect
      .poll(() => page.url(), { timeout: resolveTimeout(30_000), message: "expected the Keycloak login" })
      .toContain(`${oidcIssuerUrl}/protocol/openid-connect/auth`);
    await performKeycloakLoginForm(page, biberUsername, biberPassword);

    expect((await callback).status(), "the gate must refuse biber with 403 at /oauth2/callback").toBe(403);
  } finally {
    await context.close().catch(() => {});
  }
});
