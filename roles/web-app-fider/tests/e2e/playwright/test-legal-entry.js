const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { fiderBaseUrl, openSignIn } = require("./_shared");

const DIALOG_LINKS = { "/terms": "imprint", "/privacy": "privacy" };

exports.register = function () {
  test("legal: the links of Fider's own sign-in dialog lead to the generated pages", async ({ page }) => {
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const { entries } = JSON.parse(raw);
    test.skip(entries.length === 0, "the legal role renders no page on this host");
    await openSignIn(page);
    for (const path of Object.keys(DIALOG_LINKS)) {
      await expect(page.locator(`.c-modal-window a[href="${path}"]`), `the dialog must link ${path}`).toBeVisible();
    }
    for (const [path, topic] of Object.entries(DIALOG_LINKS)) {
      await gotoOnion(page, `${fiderBaseUrl}${path}`, { waitUntil: "domcontentloaded" });
      expect(generatedTopic(page.url(), entries), `${path} must lead to the generated page`).toBe(topic);
    }
  });
};
