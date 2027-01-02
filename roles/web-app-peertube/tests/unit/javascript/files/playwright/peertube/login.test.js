const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pollingExpect } = require("./polling-expect");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../../..");
const { DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const LOGIN = path.join(PROJECT_ROOT, "roles/web-app-peertube/tests/e2e/playwright/peertube/login.js");
const BASE_URL = `https://video.${DOMAIN}`;
const ISSUER_URL = `https://auth.${DOMAIN}/realms/${DOMAIN}`;

/**
 * Args:
 *   refused: whether PeerTube answers the configuration request of the sign-in page with 429, which makes the client
 *     fall back to the start page without a sign-in button.
 *
 * Returns:
 *   The page of a PeerTube stand-in and the navigation that loads its sign-in page.
 */
function signInPage(refused) {
  let address = "about:blank";
  const listeners = [];
  const button = {
    first: () => button,
    filter: () => button,
    count: async () => (refused ? 0 : 1),
    waitFor: async () => undefined,
    click: async () => {
      address = `${ISSUER_URL}/protocol/openid-connect/auth?client_id=${DOMAIN}`;
    },
  };
  return {
    page: {
      on: (_event, listener) => listeners.push(listener),
      url: () => address,
      locator: () => button,
      waitForLoadState: async () => undefined,
    },
    open: async () => {
      address = refused ? `${BASE_URL}/` : `${BASE_URL}/login`;
      for (const listener of listeners) {
        listener({ status: () => (refused ? 429 : 200), url: () => `${BASE_URL}/api/v1/config/` });
      }
    },
  };
}

function openKeycloakFromLogin({ page, open }) {
  const values = { PEERTUBE_BASE_URL: BASE_URL, OIDC_ISSUER_URL: ISSUER_URL, OIDC_BUTTON_TEXT: "Single Sign-On" };
  return loadInternals(
    LOGIN,
    ["openKeycloakFromLogin"],
    {
      "@playwright/test": { expect: pollingExpect },
      "./api": { gotoWithinRateLimit: open },
      "../personas": { normalizeBaseUrl: (value) => value, requireDotenvValue: (_raw, name) => values[name] },
      "../timeouts": { resolveTimeout: (value) => value },
    },
    { URL },
  ).openKeycloakFromLogin(page, "biber");
}

test("the button of the sign-in page hands over to Keycloak", async () => {
  const stand = signInPage(false);
  await openKeycloakFromLogin(stand);
  assert.match(stand.page.url(), /\/protocol\/openid-connect\/auth/);
});

test("a sign-in page without its button names the API request the rate limit refused", async () => {
  await assert.rejects(openKeycloakFromLogin(signInPage(true)), /429 for \/api\/v1\/config\//);
});
