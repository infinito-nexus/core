const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

exports.register = function (shared) {
  test("legal: the footer of the dashboard leads to a generated legal page after the sign-in", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    const raw = readEnv("LEGAL_CHECK_JSON");
    test.skip(!raw, "the legal role is not deployed");
    const spec = JSON.parse(raw);
    test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
    test.setTimeout(resolveTimeout(300_000));

    await shared.loginToDashboard(page, shared.env.biberUsername, shared.env.biberPassword);
    const entry = page.locator(spec.selector).locator("a[data-infinito-legal]").first();
    await expect(entry).toBeVisible({ timeout: resolveTimeout(30_000) });
    await entry.click({ trial: true, timeout: resolveTimeout(10_000) });
    const href = await entry.getAttribute("href");
    await shared.leaveDashboard(page);
    await gotoOnion(page, href, { waitUntil: "domcontentloaded" });
    expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
  });
};
