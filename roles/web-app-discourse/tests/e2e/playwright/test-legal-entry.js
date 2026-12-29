const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, normalizeBaseUrl, readEnv, requireDotenvValue } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const ABOUT_LINKS = { ".nav-item-tos a": "imprint", ".nav-item-privacy a": "privacy" };

function register() {
  test("legal: a click on the links of Discourse's about page opens the generated pages", async ({ page }) => {
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const { entries, page: about } = JSON.parse(raw);
    test.skip(entries.length === 0, "the legal role renders no page on this host");
    const base = normalizeBaseUrl(requireDotenvValue(process.env.DISCOURSE_BASE_URL, "DISCOURSE_BASE_URL"));
    for (const [link, topic] of Object.entries(ABOUT_LINKS)) {
      await gotoOnion(page, `${base}${about}`);
      await page.locator(link).click({ timeout: resolveTimeout(30_000) });
      await expect
        .poll(() => generatedTopic(page.url(), entries), {
          timeout: resolveTimeout(60_000),
          message: `${link} must open the generated page`,
        })
        .toBe(topic);
    }
  });
}

module.exports = { register };
