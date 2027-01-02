const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, normalizeBaseUrl, readEnv, requireDotenvValue } = require("./personas");
const { resolveTimeout } = require("./timeouts");

exports.register = function () {
  test("legal: the landing footer links the legal notice and it leads to the generated imprint", async ({ page }) => {
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const spec = JSON.parse(raw);
    test.skip(!spec.entries.some((entry) => entry.topic === "imprint"), "the legal role renders no imprint on this host");
    const base = normalizeBaseUrl(
      requireDotenvValue(process.env.PIXELFED_BASE_URL, "PIXELFED_BASE_URL"),
    ).replace(/\/$/, "");

    await page.context().clearCookies();
    await gotoOnion(page, `${base}/`);
    await expect(page.locator(`a[href="${spec.paths.imprint}"]`).first()).toBeVisible({
      timeout: resolveTimeout(60_000),
    });
    await gotoOnion(page, `${base}${spec.paths.imprint}`, { waitUntil: "domcontentloaded" });
    expect(generatedTopic(page.url(), spec.entries), "the legal notice must lead to the generated imprint").toBe("imprint");
  });
};
