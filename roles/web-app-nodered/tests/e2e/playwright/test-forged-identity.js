const { test, expect } = require("@playwright/test");
const { parseStrictBoolean, probeForgedIdentity } = require("./personas");
const { env, FLOWS, RUNS } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("forged-identity: identity headers of a visitor open neither the runs nor the flows", async ({ request }) => {
  const results = await probeForgedIdentity(request, {
    baseUrl: env.appBaseUrl,
    paths: [RUNS, FLOWS],
    identity: { username: env.adminUsername, email: env.adminEmail, groups: env.groups.administrator },
    prometheusIntegration: parseStrictBoolean(process.env.PROMETHEUS_INTEGRATION_ACTIVE, "PROMETHEUS_INTEGRATION_ACTIVE"),
  });
  for (const path of [RUNS, FLOWS]) {
    const { status, body } = results.find((result) => result.path === path);
    expect(status, `${path} must not open for a forged identity`).not.toBe(200);
    expect(body, `${path} must not answer with flows or runs`).not.toContain('"syncs"');
  }
});
