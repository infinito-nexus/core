const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, normalizeBaseUrl, performKeycloakLoginForm, readEnv, requireDotenvValue } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

test("legal: the footer leads to a generated legal page after the sign-in", async ({ page }) => {
  const raw = readEnv("LEGAL_CHECK_JSON");
  test.skip(!raw, "the legal role is not deployed");
  const spec = JSON.parse(raw);
  test.skip(spec.route !== "signed_in", "the shared legal check opens the page without a session");
  test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
  const base = normalizeBaseUrl(requireDotenvValue(process.env.SNIPE_IT_BASE_URL, "SNIPE_IT_BASE_URL")).replace(/\/$/, "");
  const issuer = normalizeBaseUrl(requireDotenvValue(process.env.OIDC_ISSUER_URL, "OIDC_ISSUER_URL"));
  const username = requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME");
  const password = requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD");
  await forgetSessions(page.context());
  await gotoOnion(page, `${base}/login`);
  await expect
    .poll(() => page.url(), { timeout: resolveTimeout(60_000), message: "the sign-in page must lead to Keycloak" })
    .toContain(`${issuer}/protocol/openid-connect/auth`);
  await performKeycloakLoginForm(page, username, password);
  await expect
    .poll(() => page.url().startsWith(base), { timeout: resolveTimeout(90_000), message: `the sign-in must lead back to ${base}` })
    .toBe(true);
  await gotoOnion(page, `${base}/`);
  const entry = page.locator(spec.selector).locator("a[data-infinito-legal]").first();
  await expect(entry).toBeVisible({ timeout: resolveTimeout(30_000) });
  await gotoOnion(page, await entry.getAttribute("href"), { waitUntil: "domcontentloaded" });
  expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
});
