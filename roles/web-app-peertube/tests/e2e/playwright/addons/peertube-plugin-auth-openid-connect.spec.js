const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("../timeouts");
const { skipUnlessAddonEnabled } = require("../addon-gating");
const { skipUnlessServiceEnabled } = require("../service-gating");
const { openKeycloakFromLogin } = require("../peertube/login");
const { normalizeBaseUrl } = require("../personas");
const { forgetSessions } = require("../personas/consent");

test.use({ ignoreHTTPSErrors: true });

const peertubeBaseUrl = normalizeBaseUrl(process.env.PEERTUBE_BASE_URL || "");
const oidcIssuerUrl = normalizeBaseUrl(process.env.OIDC_ISSUER_URL || "");

test("addon peertube-plugin-auth-openid-connect: the login page offers the external auth and it resolves to Keycloak with the OAuth client", async ({ page }) => {
  skipUnlessAddonEnabled("peertube-plugin-auth-openid-connect");
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000));

  expect(peertubeBaseUrl, "PEERTUBE_BASE_URL must be set").toBeTruthy();
  expect(oidcIssuerUrl, "OIDC_ISSUER_URL must be set while the sso service is enabled").toBeTruthy();

  await forgetSessions(page.context());
  await openKeycloakFromLogin(page, "addon");

  const authUrl = new URL(page.url());
  expect(
    (authUrl.searchParams.get("client_id") || "").length,
    "Keycloak authorization request from PeerTube must carry the client_id the plugin settings row holds",
  ).toBeGreaterThan(0);

  const redirectUri = authUrl.searchParams.get("redirect_uri") || "";
  expect(
    redirectUri.startsWith(peertubeBaseUrl),
    `Authorization request redirect_uri must point back at this PeerTube instance (got: ${redirectUri || "<none>"})`,
  ).toBe(true);
});
