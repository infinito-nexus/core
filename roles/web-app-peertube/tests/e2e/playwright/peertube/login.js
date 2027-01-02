const { expect } = require("@playwright/test");
const { gotoWithinRateLimit, openOutsideRateLimit } = require("./api");
const { normalizeBaseUrl, performKeycloakLoginForm, requireDotenvValue } = require("../personas");
const { resolveTimeout } = require("../timeouts");

const AUTHENTICATED_MARKER = "my-header .logged-in-container, my-header my-notification-dropdown";
const RATE_LIMITED = 429;

const peertubeBaseUrl = normalizeBaseUrl(requireDotenvValue(process.env.PEERTUBE_BASE_URL, "PEERTUBE_BASE_URL"));
const oidcIssuerUrl = normalizeBaseUrl(requireDotenvValue(process.env.OIDC_ISSUER_URL, "OIDC_ISSUER_URL"));
const oidcButtonText = requireDotenvValue(process.env.OIDC_BUTTON_TEXT, "OIDC_BUTTON_TEXT");

/**
 * Args:
 *   page: signed-out Playwright page that ends on the Keycloak authorization endpoint.
 *   label: assertion label.
 */
async function openKeycloakFromLogin(page, label) {
  const expectedOidcAuthUrl = `${oidcIssuerUrl}/protocol/openid-connect/auth`;
  const oidcButtonPatterns = [
    new RegExp(oidcButtonText.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "i"),
    /open\s*id\s*connect/i,
    /single\s+sign[-\s]*on/i,
    /continue\s+with\s+oidc/i,
    /sign\s*in\s+with\s+oidc/i,
  ];
  const refused = new Set();
  page.on("response", (response) => {
    if (response.status() === RATE_LIMITED) refused.add(new URL(response.url()).pathname);
  });

  await gotoWithinRateLimit(page, peertubeBaseUrl, "/login", openOutsideRateLimit);

  await expect
    .poll(
      async () => {
        if (page.url().includes(expectedOidcAuthUrl)) return page.url();
        for (const pattern of oidcButtonPatterns) {
          const candidate = page.locator("a, button").filter({ hasText: pattern }).first();
          if ((await candidate.count().catch(() => 0)) > 0) {
            await candidate
              .waitFor({ state: "visible", timeout: resolveTimeout(30_000) })
              .catch(() => {});
            await candidate.click({ timeout: resolveTimeout(30_000) }).catch(() => {});
            break;
          }
        }
        return refused.size === 0 ? page.url() : `${page.url()} (rate limit answered 429 for ${[...refused].join(", ")})`;
      },
      {
        timeout: resolveTimeout(60_000),
        message: `${label}: ${peertubeBaseUrl}/login must hand over to Keycloak through the button of the auth-openid-connect plugin`,
      },
    )
    .toContain(expectedOidcAuthUrl);
}

/**
 * Args:
 *   page: signed-out Playwright page that ends signed in to PeerTube.
 *   username: Keycloak account.
 *   password: its password.
 *   label: assertion label.
 */
async function signInViaOidc(page, username, password, label) {
  await openKeycloakFromLogin(page, label);
  await performKeycloakLoginForm(page, username, password);

  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: `${label}: expected redirect back to peertube at ${peertubeBaseUrl}`,
    })
    .toContain(peertubeBaseUrl);

  const authenticatedMarker = page.locator(AUTHENTICATED_MARKER).first();
  await expect
    .poll(
      async () => {
        if (await authenticatedMarker.isVisible().catch(() => false)) return "marker";
        const url = page.url();
        if (url.includes("/login") || url.includes("/protocol/openid-connect/auth")) return "login";
        return "pending";
      },
      {
        timeout: resolveTimeout(60_000),
        message: `${label}: expected visible authenticated peertube UI marker after OIDC login`,
      },
    )
    .toBe("marker");
}

module.exports = { AUTHENTICATED_MARKER, openKeycloakFromLogin, signInViaOidc };
