const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, normalizeBaseUrl, performKeycloakLoginForm, readEnv, requireDotenvValue } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

test("legal: the status bar leads to a generated legal page after the sign-in", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  const raw = readEnv("LEGAL_CHECK_JSON");
  test.skip(!raw, "the legal role is not deployed");
  const spec = JSON.parse(raw);
  test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
  const base = normalizeBaseUrl(requireDotenvValue(process.env.WORKSPACE_BASE_URL, "WORKSPACE_BASE_URL"));

  await forgetSessions(page.context());
  await gotoOnion(page, `${base}/`);
  await performKeycloakLoginForm(
    page,
    requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME"),
    requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD"),
  );
  const entry = page.locator(spec.selector).locator("a[data-infinito-legal]").first();
  await expect(entry).toBeVisible({ timeout: resolveTimeout(60_000) });
  await entry.click({ trial: true, timeout: resolveTimeout(10_000) });
  const href = await entry.getAttribute("href");
  await gotoOnion(page, "about:blank");
  await gotoOnion(page, href, { waitUntil: "domcontentloaded" });
  expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
});
