const { test, expect } = require("@playwright/test");
const {
  gotoOnion,
  normalizeBaseUrl,
  requireDotenvValue,
} = require("./personas");
const { forgetSessions } = require("./personas/consent");

const baseUrl = normalizeBaseUrl(process.env.BOOKWYRM_BASE_URL || "");
const canonicalDomain = requireDotenvValue(process.env.CANONICAL_DOMAIN, "CANONICAL_DOMAIN");

test.use({ ignoreHTTPSErrors: true });

test("baseline: BookWyrm responds on the canonical domain", async ({ page }) => {
  expect(baseUrl, "BOOKWYRM_BASE_URL must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  await forgetSessions(page.context());

  const response = await gotoOnion(page, `${baseUrl}/`);
  expect(response).toBeTruthy();
  expect(response.status()).toBeLessThan(500);
  expect(response.url().includes(canonicalDomain)).toBe(true);
});
