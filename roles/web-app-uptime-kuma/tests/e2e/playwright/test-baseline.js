const { test, expect } = require("@playwright/test");
const { assertCspResponseHeader, gotoOnion, normalizeBaseUrl, requireDotenvValue } = require("./personas");
const { isServiceEnabled } = require("./service-gating");

const baseUrl = normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL"));
const canonicalDomain = requireDotenvValue(process.env.CANONICAL_DOMAIN, "CANONICAL_DOMAIN");

test.use({ ignoreHTTPSErrors: true });

test("baseline: the canonical domain leads to a sign-in", async ({ page }) => {
  const response = await gotoOnion(page, `${baseUrl}/`);
  expect(response.status()).toBe(200);
  if (isServiceEnabled("sso")) {
    expect(new URL(page.url()).hostname, "the proxy sends the visitor to the sign-in").not.toBe(canonicalDomain);
    return;
  }
  expect(new URL(page.url()).hostname).toBe(canonicalDomain);
  assertCspResponseHeader(response, "front page");
  await expect(page.getByRole("button", { name: "Log in" })).toBeVisible();
});
