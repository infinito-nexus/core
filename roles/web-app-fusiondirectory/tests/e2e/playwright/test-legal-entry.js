const { test, expect } = require("@playwright/test");

const { generatedTopic } = require("./legal-check");
const { gotoOnion, normalizeBaseUrl, performKeycloakLogin, readEnv, requireDotenvValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { isSplitRealmOidc, resolveTimeout } = require("./timeouts");

exports.register = function () {
  test("legal: the signed-in header leads to a generated legal page", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    test.skip(isSplitRealmOidc(), "the clearnet pass cannot reach an onion identity provider");
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const spec = JSON.parse(raw);
    test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
    const base = normalizeBaseUrl(
      requireDotenvValue(process.env.FUSIONDIRECTORY_BASE_URL, "FUSIONDIRECTORY_BASE_URL"),
    ).replace(/\/$/, "");

    await gotoOnion(page, `${base}/`);
    await performKeycloakLogin(
      page,
      requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME"),
      requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD"),
      requireDotenvValue(process.env.CANONICAL_DOMAIN, "CANONICAL_DOMAIN"),
    );
    await gotoOnion(page, `${base}/index.php`);
    await expect(page).toHaveURL(/main\.php/, { timeout: resolveTimeout(10_000) });

    const link = page.locator(spec.selector).locator("a[data-infinito-legal]").first();
    await expect(link).toBeVisible({ timeout: resolveTimeout(10_000) });
    await gotoOnion(page, await link.getAttribute("href"), { waitUntil: "domcontentloaded" });
    expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
  });
};
