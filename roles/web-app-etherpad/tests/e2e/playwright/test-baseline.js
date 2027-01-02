const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { isServiceEnabled } = require("./service-gating");
const { apiGetOnion, assertCspResponseHeader, expectHstsWhenTls } = require("./personas");
const { env } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("baseline: the canonical domain answers and lets no anonymous visitor in", async ({ request }) => {
  const response = await apiGetOnion(request, `${env.baseUrl}/`, {
    maxRedirects: 0,
    failOnStatusCode: false,
    timeout: resolveTimeout(30_000),
  });
  expect(new URL(response.url()).hostname).toBe(env.canonicalDomain);
  if (isServiceEnabled("sso")) {
    expect(response.status(), "The gate MUST send an anonymous visitor to the sign-in").toBe(302);
    return;
  }
  expect(response.status(), "Etherpad MUST ask an anonymous visitor for a password").toBe(401);
  assertCspResponseHeader(response, "Etherpad");
  expectHstsWhenTls(response.headers(), env.baseUrl, "Etherpad");
});
