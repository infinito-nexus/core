const { randomUUID } = require("node:crypto");
const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { apiFetchOnion, keycloakAdminToken, normalizeBaseUrl, requireDotenvValue } = require("./personas");

const issuerBaseUrl = normalizeBaseUrl(requireDotenvValue(process.env.ISSUER_BASE_URL, "ISSUER_BASE_URL"));
const realmName = requireDotenvValue(process.env.KEYCLOAK_REALM_NAME, "KEYCLOAK_REALM_NAME");
const superAdminUsername = requireDotenvValue(process.env.SUPER_ADMIN_USERNAME, "SUPER_ADMIN_USERNAME");
const superAdminPassword = requireDotenvValue(process.env.SUPER_ADMIN_PASSWORD, "SUPER_ADMIN_PASSWORD");
const sharedClientId = requireDotenvValue(process.env.KEYCLOAK_SHARED_CLIENT_ID, "KEYCLOAK_SHARED_CLIENT_ID");

const realmPath = encodeURIComponent(realmName);
const openidUrl = `${issuerBaseUrl}/realms/${realmPath}/protocol/openid-connect`;
const CALL_MS = 30_000;
const UNKNOWN_CODE = { grant_type: "authorization_code", code: "unknown", redirect_uri: issuerBaseUrl };
const UNKNOWN_USER = { grant_type: "password", username: "unknown", password: "unknown" };

async function sharedClient(request) {
  const token = await keycloakAdminToken(request, issuerBaseUrl, superAdminUsername, superAdminPassword);
  const response = await apiFetchOnion(
    request,
    `${issuerBaseUrl}/admin/realms/${realmPath}/clients?clientId=${encodeURIComponent(sharedClientId)}`,
    { method: "GET", headers: { Authorization: `Bearer ${token}` }, timeout: resolveTimeout(CALL_MS) },
  );
  expect(response.status(), "looking the shared client up must succeed").toBe(200);
  const clients = await response.json();
  expect(clients.length, "the realm must hold the shared client").toBe(1);
  return clients[0];
}

async function tokenError(request, form) {
  const response = await apiFetchOnion(request, `${openidUrl}/token`, {
    method: "POST",
    form: { client_id: sharedClientId, ...form },
    timeout: resolveTimeout(CALL_MS),
  });
  return (await response.json()).error;
}

exports.register = function () {
  test.describe("keycloak shared login client", () => {
    test("shared client: the token endpoint asks for its secret and serves only the code flow", async ({ request }) => {
      const { secret } = await sharedClient(request);
      expect(await tokenError(request, UNKNOWN_CODE), "a request without the secret must be refused").toBe(
        "unauthorized_client",
      );
      expect(
        await tokenError(request, { ...UNKNOWN_CODE, client_secret: randomUUID() }),
        "a request with a wrong secret must be refused",
      ).toBe("unauthorized_client");
      expect(
        await tokenError(request, { ...UNKNOWN_CODE, client_secret: secret }),
        "with the secret Keycloak must go on to the code",
      ).toBe("invalid_grant");
      expect(
        await tokenError(request, { ...UNKNOWN_USER, client_secret: secret }),
        "the password grant must be closed even with the secret",
      ).toBe("unauthorized_client");
      expect(
        await tokenError(request, { grant_type: "client_credentials", client_secret: secret }),
        "the client itself must get no token even with the secret",
      ).toBe("unauthorized_client");
    });

    test("shared client: the sign-in page hands out no token directly", async ({ request }) => {
      const { redirectUris } = await sharedClient(request);
      test.skip(redirectUris.length === 0, "no deployed application signs in through the shared client");
      const query = new URLSearchParams({
        client_id: sharedClientId,
        redirect_uri: redirectUris[0].replace(/\*$/, ""),
        response_type: "token",
        scope: "openid",
        nonce: randomUUID(),
      });
      const response = await apiFetchOnion(request, `${openidUrl}/auth?${query}`, {
        method: "GET",
        maxRedirects: 0,
        timeout: resolveTimeout(CALL_MS),
      });
      expect(response.status(), "the implicit flow must end in a redirect, not in a login form").toBe(302);
      expect(response.headers()["location"], "the redirect must name the refusal").toContain("error=unauthorized_client");
    });
  });
};
