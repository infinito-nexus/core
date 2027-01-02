const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");

const { apiGetOnion, decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, performKeycloakLoginForm, runBiberFlow, runGuestFlow } = require("./personas");
const { forgetSessions } = require("./personas/consent");
test.use({ ignoreHTTPSErrors: true });

const GUNICORN_MAX_REQUESTS = 250;

require("./test-mcp-guest").register();
require("./test-design").register();
require("./test-design-docs").register();
require("./test-legal-entry").register();

const baseUrl = normalizeBaseUrl(process.env.LIBRETRANSLATE_BASE_URL || "");
const oidcIssuerUrl = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");
const adminUsername = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME);
const adminPassword = decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD);
const canonicalDomain = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN || "");

test.beforeEach(async ({ page }) => {
  expect(baseUrl, "LIBRETRANSLATE_BASE_URL must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  await forgetSessions(page.context());
});

test("libretranslate /languages API stays reachable without auth", async ({ request }) => {
  skipUnlessServiceEnabled("libretranslate_engine");
  const response = await request.get(`${baseUrl}/languages`, { timeout: resolveTimeout(30_000) });
  expect(response.status(), "Expected libretranslate /languages status < 400 without auth").toBeLessThan(400);
  const contentType = response.headers()["content-type"] || "";
  expect(
    contentType.includes("application/json"),
    `Expected JSON content-type for /languages, got "${contentType}"`
  ).toBe(true);
});

test("libretranslate keeps answering across a gunicorn worker recycle", async ({ request }) => {
  test.setTimeout(resolveTimeout(120_000));
  for (let sent = 1; sent <= GUNICORN_MAX_REQUESTS + 1; sent += 1) {
    const response = await apiGetOnion(request, `${baseUrl}/languages`, { timeout: resolveTimeout(15_000) });
    expect(response.status(), `libretranslate /languages request ${sent} must answer 200 across the worker recycle`).toBe(200);
  }
});

test("administrator: oauth2-proxy gates the LibreTranslate UI through Keycloak", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  expect(oidcIssuerUrl, "OIDC_ISSUER_URL must be set when OIDC is enabled").toBeTruthy();
  expect(adminUsername, "ADMIN_USERNAME must be set").toBeTruthy();
  expect(adminPassword, "ADMIN_PASSWORD must be set").toBeTruthy();

  const expectedOidcAuthUrl = `${oidcIssuerUrl}/protocol/openid-connect/auth`;
  await gotoOnion(page, `${baseUrl}/`);

  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: `expected redirect to Keycloak OIDC auth (${expectedOidcAuthUrl})`
    })
    .toContain(expectedOidcAuthUrl);

  await performKeycloakLoginForm(page, adminUsername, adminPassword);

  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: `expected redirect back to LibreTranslate at ${baseUrl}`
    })
    .toContain(canonicalDomain);

  await expect(page.locator("body")).toContainText(/translate|source|target|language/i, { timeout: resolveTimeout(60_000) });

  await gotoOnion(page, `${baseUrl}/oauth2/sign_out`, { waitUntil: "commit" }).catch(() => {});
  await forgetSessions(page.context());
  await gotoOnion(page, `${baseUrl}/`);
  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: "expected the UI to redirect to Keycloak again after logout"
    })
    .toContain(expectedOidcAuthUrl);
});

test("guest: public-landing → auth chain → never authenticated", async ({ page }) => {
  await runGuestFlow(page);
});

test("biber: app → universal logout", async ({ page }) => {
  await runBiberFlow(page);
});
