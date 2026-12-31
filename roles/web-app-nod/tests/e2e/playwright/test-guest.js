const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { HEALTHZ_PATHS, parseStrictBoolean, probeForgedIdentity, runGuestFlow } = require("./personas");

exports.register = function (shared) {
  test("guest: public landing -> login -> never authenticated", async ({ page }) => {
    await runGuestFlow(page);
  });

  test("guest: neither the page nor the API answers without a sign-in", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    test.setTimeout(resolveTimeout(180_000)); // two Keycloak round trips of the gate
    for (const path of ["/", shared.SESSION_PATH]) {
      await shared.openApp(page, path);
      await shared.expectKeycloakLogin(page, `an anonymous visit to ${path} must land on the Keycloak login`);
    }
  });

  test("guest: the access token of Nod opens nothing without a sign-in", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    test.setTimeout(resolveTimeout(120_000)); // two bounded API requests to the gate
    const credentials = [
      { Authorization: `Bearer ${shared.env.accessToken}` },
      { Cookie: `${shared.env.accessCookie}=${shared.env.accessToken}` },
    ];
    for (const headers of credentials) {
      const response = await shared.fetchApi(page, shared.SESSION_PATH, headers);
      expect(
        [302, 303, 401],
        `the gate must ask for a sign-in although the request carries the token in ${Object.keys(headers)[0]}`,
      ).toContain(response.status());
    }
  });

  test("guest: a forged identity of the owner opens no path of Nod", async ({ request }) => {
    test.setTimeout(resolveTimeout(180_000)); // one bounded request per path and identity header
    const results = await probeForgedIdentity(request, {
      baseUrl: shared.env.appBaseUrl,
      paths: ["/", shared.SESSION_PATH],
      identity: {
        username: shared.env.ownerUsername,
        email: shared.env.adminEmail,
        groups: "/roles/web-app-nod/administrator",
      },
      prometheusIntegration: parseStrictBoolean(
        process.env.PROMETHEUS_INTEGRATION_ACTIVE,
        "PROMETHEUS_INTEGRATION_ACTIVE",
      ),
    });
    for (const result of results.filter(({ path }) => !HEALTHZ_PATHS.includes(path))) {
      expect(result.status, `${result.path}: the gate must not trust an identity header of the client`).not.toBe(200);
    }
  });
};
