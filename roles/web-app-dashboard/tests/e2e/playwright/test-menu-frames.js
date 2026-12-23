const { test, expect } = require("./fixtures/onion-test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");

exports.register = function (shared) {
  test("every page the dashboard links into its iframe loads there", async ({ page }) => {
    await gotoOnion(page, "/", { waitUntil: "domcontentloaded" });
    await shared.waitForDashboardReady(page);
    const urls = await page
      .locator("a.iframe-link[href]")
      .evaluateAll((links) => [...new Set(links.map((link) => link.href))]);
    if (shared.isServiceEnabled("legal")) {
      expect(
        urls.filter((url) => new URL(url).pathname.endsWith("/imprint.html")),
        `Expected the footer to embed the imprint, the dashboard embeds ${urls.join(", ")}`
      ).not.toEqual([]);
    }

    test.setTimeout(resolveTimeout(60_000 * (urls.length + 1)));
    const failures = [];
    for (const url of urls) {
      await gotoOnion(page, `/?iframe=${encodeURIComponent(url)}`, { waitUntil: "domcontentloaded" });
      await shared.expectFrameLoaded(page, url).catch((error) => failures.push(error.message));
    }
    expect(failures, failures.join("\n")).toEqual([]);
  });
};
