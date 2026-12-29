const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { resolveTimeout } = require("./timeouts");

exports.register = function (shared) {
  const { env } = shared;

  async function signIn(page) {
    if (env.oidcEnabled) {
      await shared.signInViaZammadOidc(page, env.adminUsername, env.adminPassword, "administrator");
      return;
    }
    const answer = await shared.signInWithZammadPassword(page, env.adminUsername, env.adminPassword);
    expect(answer.ok(), `the administrator must sign in with its password, got ${answer.status()}`).toBe(true);
  }

  const PLACES = {
    "the sidebar of the signed-in app": {
      place: "#navigation",
      open: async (page) => {
        await signIn(page);
        await gotoOnion(page, `${env.zammadBaseUrl}/#dashboard`);
      },
    },
    "the sign-in page of the mobile app": {
      place: "#app main.m-auto",
      open: (page) => gotoOnion(page, `${env.zammadBaseUrl}/mobile/login`),
    },
    "the home page of the mobile app": {
      place: "#app main > .p-4",
      open: async (page) => {
        await signIn(page);
        await gotoOnion(page, `${env.zammadBaseUrl}/mobile/`);
      },
    },
  };

  for (const [name, { place, open }] of Object.entries(PLACES)) {
    test(`legal: ${name} leads to the generated pages`, async ({ page }) => {
      const raw = readEnv("LEGAL_CHECK_JSON");
      test.skip(!raw, "the legal role is not deployed");
      const { entries } = JSON.parse(raw);
      test.skip(entries.length === 0, "the legal role renders no page on this host");
      test.setTimeout(resolveTimeout(180_000));
      await open(page);
      const links = page.locator(place).locator("a[data-infinito-legal]");
      await expect(links.first(), `${place} must show the legal links`).toBeVisible({ timeout: resolveTimeout(60_000) });
      for (const href of await links.evaluateAll((anchors) => anchors.map((anchor) => anchor.href))) {
        await gotoOnion(page, href, { waitUntil: "domcontentloaded" });
        expect(generatedTopic(page.url(), entries), `${href} must be a generated page`).not.toBe("");
      }
    });
  }
};
