const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { base, openSignIn, shown, signIn } = require("./_shared");

const PLACES = {
  "Akaunting's own sign-in page": openSignIn,
  "the admin layout after the sign-in": async (page) => {
    await signIn(page);
    await gotoOnion(page, `${base}/1`);
  },
};

test.use({ ignoreHTTPSErrors: true });

for (const [place, open] of Object.entries(PLACES)) {
  test(`legal: the footer of ${place} leads to a generated legal page`, async ({ page }) => {
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const spec = JSON.parse(raw);
    test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
    const link = `${spec.selector} a[data-infinito-legal]`;
    await open(page);
    await shown(link)(page);
    await gotoOnion(page, await page.locator(link).first().getAttribute("href"), { waitUntil: "domcontentloaded" });
    expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
  });
}
