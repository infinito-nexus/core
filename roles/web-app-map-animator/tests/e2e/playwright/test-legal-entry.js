const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { resolveTimeout } = require("./timeouts");

exports.register = function (shared) {
  test("legal: the editor sidebar leads to a generated legal page after the sign-in", async ({ page }) => {
    test.setTimeout(resolveTimeout(240_000));
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const spec = JSON.parse(raw);
    test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
    await shared.loginToApp(page, shared.env.biberUsername, shared.env.biberPassword);
    const entry = page.locator(spec.selector).locator("a[data-infinito-legal]").first();
    await expect(entry).toBeVisible({ timeout: resolveTimeout(60_000) });
    await gotoOnion(page, await entry.getAttribute("href"), { waitUntil: "domcontentloaded" });
    expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
  });
};
