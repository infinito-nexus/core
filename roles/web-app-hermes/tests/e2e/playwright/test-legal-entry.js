const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const BAR = "#infinito-menu";

/**
 * Returns:
 *   What the legal role publishes for this site; skips the test without a page.
 */
function legalPages() {
  const raw = readEnv("LEGAL_CHECK_JSON");
  test.skip(!raw, "the legal role is not deployed");
  const spec = JSON.parse(raw);
  test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
  return spec;
}

/**
 * Args:
 *   page: Playwright page that shows the entry.
 *   entry: locator of the link.
 *   entries: the generated pages of this site.
 */
async function leadsToGeneratedPage(page, entry, entries) {
  await expect(entry).toBeVisible({ timeout: resolveTimeout(60_000) });
  await entry.click({ trial: true, timeout: resolveTimeout(10_000) });
  await gotoOnion(page, await entry.getAttribute("href"), { waitUntil: "domcontentloaded" });
  expect(generatedTopic(page.url(), entries), "the entry must lead to a generated legal page").not.toBe("");
}

exports.register = function (shared) {
  test("legal: the sign-in page leads to a generated legal page", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    const spec = legalPages();
    await shared.openSignIn(page);
    await leadsToGeneratedPage(page, page.locator(spec.selector).locator("a[data-infinito-legal]").first(), spec.entries);
  });

  test("legal: the platform bar in the Webapp leads to a generated legal page", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    skipUnlessServiceEnabled("menu");
    const spec = legalPages();
    await shared.signIn(page);
    await page.locator(`${BAR} .tab`).click({ timeout: resolveTimeout(60_000) });
    await page.locator(`${BAR} .legal button`).click({ timeout: resolveTimeout(10_000) });
    await leadsToGeneratedPage(page, page.locator(`${BAR} .legal .entry-privacy a`), spec.entries);
  });
};
