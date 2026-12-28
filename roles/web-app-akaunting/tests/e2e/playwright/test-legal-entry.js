const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { base, shown, signIn } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("legal: the admin footer leads to a generated legal page after the sign-in", async ({ page }) => {
  const raw = readEnv("LEGAL_CHECK_JSON");
  test.skip(!raw, "the legal role is not deployed");
  const spec = JSON.parse(raw);
  test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
  const link = `${spec.selector} a[data-infinito-legal]`;
  await signIn(page);
  await gotoOnion(page, `${base}/1`);
  await shown(link)(page);
  await gotoOnion(page, await page.locator(link).first().getAttribute("href"), { waitUntil: "domcontentloaded" });
  expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
});
