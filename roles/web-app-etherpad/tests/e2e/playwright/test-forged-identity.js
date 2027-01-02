const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { apiGetOnion, parseStrictBoolean, probeForgedIdentity, requireDotenvValue } = require("./personas");
const { env } = require("./_shared");

const ADMIN_PATHS = ["/admin/", "/admin-auth/"];

test.use({ ignoreHTTPSErrors: true });

function expectRefused(label, status) {
  expect(status >= 200 && status < 300, `${label} MUST be refused, got ${status}`).toBe(false);
}

test("forged-identity: forged identity headers open no Etherpad session on any probed path", async ({ request }) => {
  const results = await probeForgedIdentity(request, {
    baseUrl: env.baseUrl,
    paths: ["/", "/p/forged-identity", ...ADMIN_PATHS],
    identity: {
      username: env.adminUsername,
      email: requireDotenvValue(process.env.ADMIN_EMAIL, "ADMIN_EMAIL"),
      groups: env.administratorGroup,
    },
    prometheusIntegration: parseStrictBoolean(
      process.env.PROMETHEUS_INTEGRATION_ACTIVE,
      "PROMETHEUS_INTEGRATION_ACTIVE",
    ),
  });

  for (const result of results) {
    expect(result.body, `${result.path}: a forged identity MUST NOT be signed in`).not.toContain('id="logout"');
  }
  for (const path of ["/", ...ADMIN_PATHS]) {
    expectRefused(`forged ${path}`, results.find((result) => result.path === path).status);
  }

  const replay = await apiGetOnion(request, `${env.baseUrl}/admin-auth/`, {
    maxRedirects: 0,
    failOnStatusCode: false,
    timeout: resolveTimeout(30_000),
  });
  expectRefused("/admin-auth/ with the cookies of the forged requests", replay.status());
});
