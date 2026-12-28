const { test, expect } = require("@playwright/test");

const {
  gotoOnion,
  normalizeBaseUrl,
  requireDotenvValue,
} = require("./personas");
const { forgetSessions } = require("./personas/consent");
test.use({ ignoreHTTPSErrors: true });

const baseUrl = normalizeBaseUrl(process.env.AKAUNTING_BASE_URL || "");
const canonicalDomain = requireDotenvValue(process.env.CANONICAL_DOMAIN, "CANONICAL_DOMAIN");

test("baseline: Akaunting responds on the canonical domain", async ({ page }) => {
  expect(baseUrl, "AKAUNTING_BASE_URL must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  await forgetSessions(page.context());

  const r = await gotoOnion(page, `${baseUrl}/`);
  expect(r).toBeTruthy();
  expect(r.status()).toBeLessThan(500);
  expect(r.url().includes(canonicalDomain)).toBe(true);
});
