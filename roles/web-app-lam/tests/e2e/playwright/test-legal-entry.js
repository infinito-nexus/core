const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { open } = require("./_shared");

exports.register = function () {
  test("legal: the header leads to a generated legal page behind the sign-in proxy", async ({ page }) => {
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const spec = JSON.parse(raw);
    test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
    const link = `${spec.selector} a[data-infinito-legal]`;
    await open(page, "login.php", link);
    await gotoOnion(page, await page.locator(link).first().getAttribute("href"), { waitUntil: "domcontentloaded" });
    expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
  });
};
