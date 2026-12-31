const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, normalizeBaseUrl, performKeycloakLoginForm, readEnv, requireDotenvValue } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { resolveTimeout } = require("./timeouts");
const { OWN_LOGOUT } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("legal: the admin footer leads to a generated legal page after the sign-in", async ({ page }) => {
  const raw = readEnv("LEGAL_CHECK_JSON");
  test.skip(!raw, "the legal role is not deployed");
  const spec = JSON.parse(raw);
  test.skip(spec.route !== "signed_in", "the shared legal check opens the page without a session");
  test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
  const base = normalizeBaseUrl(requireDotenvValue(process.env.YOURLS_BASE_URL, "YOURLS_BASE_URL")).replace(/\/$/, "");
  const issuer = normalizeBaseUrl(requireDotenvValue(process.env.OIDC_ISSUER_URL, "OIDC_ISSUER_URL"));
  const username = requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME");
  const password = requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD");
  const admin = `${base}${spec.page}`;
  await forgetSessions(page.context());
  await gotoOnion(page, admin);
  await expect
    .poll(() => page.url(), { timeout: resolveTimeout(60_000), message: "the admin page must lead to Keycloak" })
    .toContain(`${issuer}/protocol/openid-connect/auth`);
  await performKeycloakLoginForm(page, username, password);
  await expect
    .poll(() => page.url().startsWith(admin), { timeout: resolveTimeout(90_000), message: `the sign-in must lead back to ${admin}` })
    .toBe(true);
  await gotoOnion(page, admin);
  await expect(page.locator(OWN_LOGOUT)).toBeVisible({ timeout: resolveTimeout(30_000) });
  const entry = page.locator(spec.selector).locator("a[data-infinito-legal]").first();
  await expect(entry).toBeVisible({ timeout: resolveTimeout(30_000) });
  await gotoOnion(page, await entry.getAttribute("href"), { waitUntil: "domcontentloaded" });
  expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
});
