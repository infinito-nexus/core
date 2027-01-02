const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { resolveTimeout } = require("./timeouts");

exports.register = function (shared) {
  test("legal: the footer of the signed-in app leads to the generated pages", async ({ page }) => {
    shared.skipUnlessServiceEnabled("ldap");
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const { entries } = JSON.parse(raw);
    test.skip(entries.length === 0, "the legal role renders no page on this host");
    test.setTimeout(resolveTimeout(180_000));
    const signIn = shared.env.ssoEnabled ? shared.runKixLogin : shared.runKixDirectoryLogin;
    await signIn(page, shared.env.adminUsername, shared.env.adminPassword);
    const links = page.locator(".footer-wrapper a[data-infinito-legal]");
    await expect(links.first(), "the footer must show the legal links").toBeVisible({ timeout: resolveTimeout(60_000) });
    const hrefs = await links.evaluateAll((anchors) => anchors.map((anchor) => anchor.href));
    for (const index of hrefs.keys()) {
      await links.nth(index).click({ trial: true, timeout: resolveTimeout(10_000) });
    }
    for (const href of hrefs) {
      await gotoOnion(page, href, { waitUntil: "domcontentloaded" });
      expect(generatedTopic(page.url(), entries), `${href} must be a generated page`).not.toBe("");
    }
  });
};
