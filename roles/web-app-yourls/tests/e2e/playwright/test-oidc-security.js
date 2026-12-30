const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");
const { apiFetchOnion, normalizeBaseUrl, decodeDotenvQuotedValue, performKeycloakLoginForm, gotoOnion } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { OWN_LOGOUT } = require("./_shared");

const baseUrl = normalizeBaseUrl(process.env.YOURLS_BASE_URL || "");
const oidcIssuerUrl = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");
const adminUsername = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME || "");
const adminPassword = decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD || "");
const adminNativePassword = decodeDotenvQuotedValue(process.env.ADMIN_NATIVE_PASSWORD || "");

const FORGED_IDENTITY_HEADERS = {
  "X-Forwarded-Preferred-Username": "administrator",
  "X-Forwarded-User": "administrator",
  "X-Forwarded-Email": "administrator@example.com",
  "X-Forwarded-Groups": "/roles/web-app-yourls/administrator",
};

test.use({ ignoreHTTPSErrors: true });

test("oidc-security: a forged identity header cannot bypass the oauth2-proxy gate", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  expect(baseUrl, "YOURLS_BASE_URL must be set").toBeTruthy();
  expect(oidcIssuerUrl, "OIDC_ISSUER_URL must be set").toBeTruthy();

  const expectedBase = baseUrl.replace(/\/$/, "");
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    extraHTTPHeaders: FORGED_IDENTITY_HEADERS,
  });
  try {
    const page = await context.newPage();
    await gotoOnion(page, `${expectedBase}/admin/`, { waitUntil: "domcontentloaded" });

    await expect
      .poll(() => page.url(), {
        timeout: resolveTimeout(60_000),
        message: "a forged identity header must be bounced to Keycloak, never into the YOURLS admin",
      })
      .toContain("openid-connect/auth");

    await expect(
      page.locator(OWN_LOGOUT),
      "no authenticated YOURLS admin session may be minted from a forged header",
    ).toHaveCount(0);
  } finally {
    await context.close();
  }
});

test("oidc-security: the trusted-header bridge stays inert while SSO is disabled", async ({ browser }) => {
  skipUnlessServiceDisabled("sso");
  expect(baseUrl, "YOURLS_BASE_URL must be set").toBeTruthy();

  const expectedBase = baseUrl.replace(/\/$/, "");
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    extraHTTPHeaders: FORGED_IDENTITY_HEADERS,
  });
  try {
    const page = await context.newPage();
    await gotoOnion(page, `${expectedBase}/admin/`, { waitUntil: "domcontentloaded" });

    await expect(
      page.locator(OWN_LOGOUT),
      "a forged identity header must never mint a YOURLS admin session while SSO is disabled",
    ).toHaveCount(0);
    await expect(
      page.locator('input#password[name="password"]'),
      "with SSO disabled and the bridge inert, YOURLS must fall back to its own login form",
    ).toBeVisible({ timeout: resolveTimeout(30_000) });
  } finally {
    await context.close();
  }
});

test("oidc-security: injected identity headers cannot re-identify an authenticated session", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  expect(adminUsername, "ADMIN_USERNAME must be set").toBeTruthy();
  expect(adminPassword, "ADMIN_PASSWORD must be set").toBeTruthy();
  await forgetSessions(page.context());

  const expectedBase = baseUrl.replace(/\/$/, "");
  const adminUrl = `${expectedBase}/admin/`;

  await gotoOnion(page, adminUrl);
  await performKeycloakLoginForm(page, adminUsername, adminPassword);
  await expect
    .poll(() => page.url(), { timeout: resolveTimeout(90_000), message: `expected redirect back to ${adminUrl}` })
    .toContain(adminUrl);

  await gotoOnion(page, adminUrl, { waitUntil: "domcontentloaded" });
  await expect(
    page.locator(OWN_LOGOUT),
    "the genuine oauth2 session must be authenticated before the injection probe",
  ).toBeVisible({ timeout: resolveTimeout(30_000) });

  const forgedMarker = "forgedescalationprobe";
  await page.setExtraHTTPHeaders({
    "X-Forwarded-Preferred-Username": forgedMarker,
    "X-Forwarded-User": forgedMarker,
    "X-Forwarded-Email": `${forgedMarker}@attacker.invalid`,
    "X-Forwarded-Name": forgedMarker,
    "X-Forwarded-Groups": "/roles/web-app-yourls/administrator",
    "X-Auth-Request-Preferred-Username": forgedMarker,
    "X-Auth-Request-User": forgedMarker,
    "X-Auth-Request-Email": `${forgedMarker}@attacker.invalid`,
    "Remote-User": forgedMarker,
  });
  await gotoOnion(page, adminUrl, { waitUntil: "domcontentloaded" });

  await expect(
    page.locator(OWN_LOGOUT),
    "the genuine oauth2 session must survive the injection probe",
  ).toBeVisible({ timeout: resolveTimeout(30_000) });
  expect(
    (await page.content()).toLowerCase(),
    "the oauth2-proxy identity must win; an injected header must not switch the YOURLS_USER",
  ).not.toContain(forgedMarker);
});

test("oidc-security: the interface refuses the platform password and takes the password of its own", async ({ request }) => {
  skipUnlessServiceEnabled("sso");
  expect(adminUsername, "ADMIN_USERNAME must be set").toBeTruthy();
  expect(adminPassword, "ADMIN_PASSWORD must be set").toBeTruthy();
  expect(adminNativePassword, "ADMIN_NATIVE_PASSWORD must be set").toBeTruthy();

  const stats = async (password) => {
    const response = await apiFetchOnion(request, `${baseUrl.replace(/\/$/, "")}/yourls-api.php`, {
      method: "POST",
      form: { username: adminUsername, password, action: "db-stats", format: "json" },
    });
    return (await response.text()).includes('"total_links"');
  };

  expect(await stats(adminNativePassword), "the password of its own opens the interface").toBe(true);
  expect(await stats(adminPassword), "the platform password must not open the interface").toBe(false);
});
