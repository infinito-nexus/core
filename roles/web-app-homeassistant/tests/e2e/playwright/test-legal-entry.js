const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, normalizeBaseUrl, readEnv, requireDotenvValue } = require("./personas");
const { resolveTimeout } = require("./timeouts");

exports.register = function () {
  test("legal: the start page sends a visitor to a sign-in page that leads to a generated legal page", async ({ page }) => {
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const spec = JSON.parse(raw);
    test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
    const base = normalizeBaseUrl(
      requireDotenvValue(process.env.HOMEASSISTANT_BASE_URL, "HOMEASSISTANT_BASE_URL"),
    ).replace(/\/$/, "");

    await page.context().clearCookies();
    await gotoOnion(page, `${base}/`);
    const link = page.locator(spec.selector).locator("a[data-infinito-legal]").first();
    await expect(link).toBeVisible({ timeout: resolveTimeout(60_000) });
    await gotoOnion(page, await link.getAttribute("href"), { waitUntil: "domcontentloaded" });
    expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
  });
};
