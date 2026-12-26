const { test, expect } = require("@playwright/test");

const {
  assertInjectedAssetLoadsWithoutCspBlock,
  decodeDotenvJsonList,
  decodeDotenvQuotedValue,
  gotoOnion,
  requireDotenvValue,
  runAdminFlow,
  runBiberFlow,
  runGuestFlow,
} = require("./personas");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

require("./test-design").register();
require("./test-logout-choices").register();
require("./test-logout-device").register();
require("./test-logout-backchannel").register();
require("./test-logout-session-watch").register();

const appBaseUrl = decodeDotenvQuotedValue(process.env.APP_BASE_URL);
const canonicalDomain = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN);
const cdnBaseUrl = requireDotenvValue(process.env.CDN_BASE_URL, "CDN_BASE_URL");

const cdnAssetHosts = [cdnBaseUrl]
  .filter(Boolean)
  .map((url) => {
    try {
      return new URL(url).host.toLowerCase();
    } catch {
      return null;
    }
  })
  .filter(Boolean);

test.beforeEach(() => {
  expect(appBaseUrl, "APP_BASE_URL must be set in the Playwright env file").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set in the Playwright env file").toBeTruthy();
  expect(
    cdnAssetHosts.length,
    "CDN_BASE_URL must be set in the Playwright env file (logout.js is served from the CDN host)"
  ).toBeGreaterThan(0);
});

const logoutTargetRoles = decodeDotenvJsonList(
  process.env.LOGOUT_TARGET_ROLES_JSON,
  "LOGOUT_TARGET_ROLES_JSON"
);

for (const target of logoutTargetRoles) {
  test(`universal-logout: ${target.id} actually loads logout.js without CSP block`, async ({ page }) => {
    test.skip(
      Boolean(target.is_proxy_gated),
      `${target.id} is oauth2-proxy-gated: its anonymous landing is the IdP login page, so the injected logout.js is verified by that app's own authenticated persona e2e, not this anonymous check`
    );
    expect(
      target.canonical_url,
      `Expected canonical_url in LOGOUT_TARGET_ROLES_JSON entry for ${target.id}`
    ).toBeTruthy();
    const url = `${target.canonical_url.replace(/\/$/, "")}/`;

    const referenceResp = await page.request.get(url, { ignoreHTTPSErrors: true });
    expect(
      referenceResp.status(),
      `${target.id}: GET ${url} returned ${referenceResp.status()} — surface must respond for the logout assertion to be meaningful`
    ).toBeLessThan(500);
    const referenceHtml = await referenceResp.text();
    const ownHost = new URL(url).host;
    let landedHost = new URL(referenceResp.url()).host;
    if (landedHost === ownHost && !referenceHtml.includes("logout.js")) {
      await gotoOnion(page, url, { waitUntil: "domcontentloaded" });
      await page
        .waitForURL((landed) => new URL(landed).host !== ownHost, { timeout: resolveTimeout(15_000) })
        .catch(() => {});
      landedHost = new URL(page.url()).host;
    }
    if (landedHost !== ownHost && !referenceHtml.includes("logout.js")) {
      const idpHost = new URL(requireDotenvValue(process.env.OIDC_ISSUER_URL, "OIDC_ISSUER_URL")).host;
      expect(
        landedHost,
        `${target.id}: anonymous GET ${url} landed on ${landedHost}, which is neither its own host nor the IdP ${idpHost} — that is a routing fault, not an SSO handoff`
      ).toBe(idpHost);
      test.skip(true, `${target.id}: its anonymous surface auto-redirects to the IdP (app-level SSO, the same condition is_proxy_gated already declares above), so no anonymous HTML of this role exists for the injected logout.js to appear in`);
    }
    expect(
      referenceHtml,
      `${target.id}: HTML response from ${url} does not contain a 'logout.js' script reference`
    ).toContain("logout.js");

    await assertInjectedAssetLoadsWithoutCspBlock(page, {
      url,
      hostCandidates: cdnAssetHosts,
      resourceTypes: ["script"],
      label: target.id,
    });
  });
}

// Persona scenarios.
// Bodies live in the shared helper roles/test-e2e-playwright/files/personas.js
// so every role's persona flow stays consistent.

test("guest: public-landing → auth chain → never authenticated", async ({ page }) => {
  await runGuestFlow(page);
});

test("biber: app → universal logout", async ({ page }) => {
  await runBiberFlow(page);
});

test("administrator: app → universal logout", async ({ page }) => {
  await runAdminFlow(page);
});
