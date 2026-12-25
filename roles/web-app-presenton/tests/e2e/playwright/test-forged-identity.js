const { test, expect } = require("@playwright/test");
const { decodeDotenvQuotedValue, parseStrictBoolean, probeForgedIdentity } = require("./personas");
const { env, PRESENTATIONS, STATUS, USERS } = require("./_shared");

const SESSION_COOKIE = "presenton_session";

test.use({ ignoreHTTPSErrors: true });

test("forged-identity: forged administrator headers open no Presenton session", async ({ request }) => {
  const results = await probeForgedIdentity(request, {
    baseUrl: env.appBaseUrl,
    paths: ["/", STATUS, `${PRESENTATIONS}/all`, USERS, "/infinito/session"],
    identity: {
      username: env.adminUsername,
      email: decodeDotenvQuotedValue(process.env.ADMIN_EMAIL),
      groups: "/roles/web-app-presenton/administrator",
    },
    prometheusIntegration: parseStrictBoolean(process.env.PROMETHEUS_INTEGRATION_ACTIVE, "PROMETHEUS_INTEGRATION_ACTIVE"),
  });

  for (const { path, status, setCookieNames, body } of results) {
    expect(setCookieNames, `${path} must not hand a session to a forged header`).not.toContain(SESSION_COOKIE);
    expect(body, `${path} answered ${status} and must not treat a forged header as signed in`).not.toMatch(
      /"authenticated"\s*:\s*true/,
    );
    if (path.startsWith("/api/v1/") && path !== STATUS) {
      expect(status, `${path} must refuse a forged header`).not.toBe(200);
    }
  }
});
