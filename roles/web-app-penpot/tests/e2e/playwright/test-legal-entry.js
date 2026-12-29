const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { resolveTimeout } = require("./timeouts");

exports.register = (shared) => {
  const { test, expect, env, isServiceEnabled, penpotLdapLogin, penpotNativeLogin, penpotOidcLogin } = shared;

  async function signIn(page) {
    if (isServiceEnabled("sso")) return penpotOidcLogin(page, env.adminUsername, env.adminPassword);
    const login = isServiceEnabled("ldap") ? penpotLdapLogin : penpotNativeLogin;
    return login(page, env.adminEmail, env.adminPassword);
  }

  test("legal: the sidebar of the signed-in app leads to the generated pages", async ({ page }) => {
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const { entries } = JSON.parse(raw);
    test.skip(entries.length === 0, "the legal role renders no page on this host");
    test.setTimeout(resolveTimeout(120_000));
    await signIn(page);
    const links = page.locator("[data-testid='dashboard-sidebar'] a[data-infinito-legal]");
    await expect(links.first(), "the sidebar must show the legal links").toBeVisible({ timeout: resolveTimeout(30_000) });
    for (const href of await links.evaluateAll((anchors) => anchors.map((anchor) => anchor.href))) {
      await gotoOnion(page, href, { waitUntil: "domcontentloaded" });
      expect(generatedTopic(page.url(), entries), `${href} must be a generated page`).not.toBe("");
    }
  });
};
