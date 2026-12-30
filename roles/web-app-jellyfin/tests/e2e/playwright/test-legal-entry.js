const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { isServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

exports.register = function (shared) {
  async function openDrawer(page) {
    await shared.signInAsLocalAdministrator(page, "legal");
    await page.locator(".skinHeader .mainDrawerButton").click({ timeout: resolveTimeout(30_000) });
  }

  async function signOutInTheApp(page) {
    await openDrawer(page);
    await page.locator(".mainDrawer .btnLogout").click({ timeout: resolveTimeout(30_000) });
  }

  async function signOutCentrallyAndReturn(page) {
    await shared.signInAsLocalAdministrator(page, "legal");
    await shared.logout(page, "legal");
  }

  const PLACES = {
    "the drawer of the signed-in app": { place: ".mainDrawer", open: openDrawer },
    "the sign-in page after a sign-out": {
      place: "#loginPage",
      open: isServiceEnabled("logout") ? signOutCentrallyAndReturn : signOutInTheApp,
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
      await expect(links.first(), `${place} must show the legal links`).toBeInViewport({ timeout: resolveTimeout(30_000) });
      for (const href of await links.evaluateAll((anchors) => anchors.map((anchor) => anchor.href))) {
        await gotoOnion(page, href, { waitUntil: "domcontentloaded" });
        expect(generatedTopic(page.url(), entries), `${href} must be a generated page`).not.toBe("");
      }
    });
  }
};
