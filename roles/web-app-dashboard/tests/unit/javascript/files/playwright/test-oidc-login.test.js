const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const { DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));

const LOGOUT = `https://auth.${DOMAIN}/realms/main/protocol/openid-connect/logout`;
const SIGNED_OUT = `https://logout.${DOMAIN}`;
const NAMED_RETURN = `?${new URLSearchParams({ client_id: "main", post_logout_redirect_uri: SIGNED_OUT })}`;

const TOR_SUFFIX = ".onion";
const ONION_SIGNED_OUT = `http://logout.${"a".repeat(56)}${TOR_SUFFIX}/`;
const ONION_RETURN = `?${new URLSearchParams({ client_id: "main", post_logout_redirect_uri: `https://auth.${DOMAIN}/infinito/logout-return/tor` })}`;

const { confirmLogoutIfNeeded } = loadInternals(
  path.join(PROJECT_ROOT, "roles/web-app-dashboard/tests/e2e/playwright/test-oidc-login.js"),
  ["confirmLogoutIfNeeded"],
  {
    "./fixtures/onion-test": {},
    "./timeouts": { resolveTimeout: (ms) => ms },
    "./personas": {
      decodeDotenvQuotedValue: (value) => value,
      normalizeBaseUrl: (value) => value,
      requireDotenvValue: (value, name) => (name === "TOR_SUFFIX" ? TOR_SUFFIX : `https://${name.toLowerCase()}.${DOMAIN}`),
    },
  },
  { setTimeout, URL },
);

/**
 * Args:
 *   query: the query of the sign-out link that opened Keycloak's confirmation.
 *   landing: where Keycloak sends the browser once its sign-out page has loaded.
 *
 * Returns:
 *   A page on that confirmation. The click only starts the sign-out; waitForURL lets the browser move on to the landing.
 */
function confirmationPage(query, landing) {
  let url = `${LOGOUT}${query}`;
  const button = {
    first: () => button,
    isVisible: async () => true,
    click: async () => {
      url = `${LOGOUT}/logout-confirm`;
    },
  };
  return {
    url: () => url,
    getByRole: () => button,
    locator: () => button,
    waitForURL: async (matches) => {
      url = landing;
      assert.ok(matches(new URL(url)), `the browser went to ${url}`);
    },
  };
}

test("a sign-out that names a return address ends only once the browser is there", async () => {
  const page = confirmationPage(NAMED_RETURN, `${SIGNED_OUT}/`);
  await confirmLogoutIfNeeded(page);
  assert.equal(page.url(), `${SIGNED_OUT}/`);
});

test("a sign-out that ends anywhere else fails", async () => {
  const page = confirmationPage(NAMED_RETURN, `https://dashboard.${DOMAIN}/`);
  await assert.rejects(confirmLogoutIfNeeded(page), /the browser went to/);
});

test("a sign-out that returns to the onion ends on the onion address behind the redirect", async () => {
  const page = confirmationPage(ONION_RETURN, ONION_SIGNED_OUT);
  await confirmLogoutIfNeeded(page);
  assert.equal(page.url(), ONION_SIGNED_OUT);
});

test("a sign-out that should return to the onion fails on a ClearNet page", async () => {
  const page = confirmationPage(ONION_RETURN, `${SIGNED_OUT}/`);
  await assert.rejects(confirmLogoutIfNeeded(page), /the browser went to/);
});

test("a sign-out without a return address stays on Keycloak's page", async () => {
  const page = confirmationPage("", `${SIGNED_OUT}/`);
  await confirmLogoutIfNeeded(page);
  assert.equal(page.url(), `${LOGOUT}/logout-confirm`);
});
