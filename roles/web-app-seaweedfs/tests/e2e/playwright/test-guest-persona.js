const { test } = require("@playwright/test");
const { gotoOnion } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { skipUnlessServiceEnabled } = require("./service-gating");

exports.register = function (shared) {
  const { env, isAuthChain, expect } = shared;

  async function assertRedirectedToAuth(page, targetUrl) {
    await gotoOnion(page, targetUrl, { waitUntil: "domcontentloaded" });
    await page.waitForLoadState("networkidle").catch(() => {});
    expect(
      isAuthChain(page.url()),
      `guest must be redirected to the auth chain at ${targetUrl}, got ${page.url()}`
    ).toBe(true);
  }

  test("guest: redirected to auth, never reaches Filer or Master", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    await assertRedirectedToAuth(page, env.filerUrl);
    await forgetSessions(page.context());
    await assertRedirectedToAuth(page, env.masterUrl);
  });
};
