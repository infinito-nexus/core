const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { gotoOnion } = require("./personas");
const {
  env,
  expectKeycloak,
  expectLine,
  guestsEnabled,
  newPadName,
  padText,
  signIn,
  writeLine,
} = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

async function withPadOfTheAdministrator(browser, fn) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const page = await context.newPage();
    const path = `/p/${newPadName("guests")}`;
    await signIn(page, env.adminUsername, env.adminPassword, path);
    await writeLine(page, "line of the administrator");
    await fn({ page, path });
  } finally {
    await context.close();
  }
}

test("guest: the link of a pad leads to Keycloak while guests are switched off", async ({ browser, page }) => {
  skipUnlessServiceEnabled("sso");
  test.skip(guestsEnabled(), "ETHERPAD_GUESTS_ENABLED=true");
  test.setTimeout(resolveTimeout(300_000));
  await withPadOfTheAdministrator(browser, async ({ path }) => {
    await expectKeycloak(page, path);
  });
});

test("guest: reads and writes an existing pad by its link while guests are switched on", async ({ browser, page }) => {
  skipUnlessServiceEnabled("sso");
  test.skip(!guestsEnabled(), "ETHERPAD_GUESTS_ENABLED=false");
  test.setTimeout(resolveTimeout(300_000));
  await withPadOfTheAdministrator(browser, async ({ page: administrator, path }) => {
    await gotoOnion(page, `${env.baseUrl}${path}`);
    await expectLine(page, "line of the administrator", "The guest MUST read the pad");
    await writeLine(page, "line of the guest");
    await expectLine(administrator, "line of the guest", "The administrator MUST see the text of the guest");
  });
});

test("guest: creates no pad and sees neither the start page nor the administration page", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  test.skip(!guestsEnabled(), "ETHERPAD_GUESTS_ENABLED=false");
  test.setTimeout(resolveTimeout(240_000));
  await gotoOnion(page, `${env.baseUrl}/p/${newPadName("missing")}`);
  await expect(page.locator("#permissionDenied"), "A guest MUST NOT create a pad").toBeVisible({
    timeout: resolveTimeout(60_000),
  });
  await expect(padText(page)).toHaveCount(0);
  await expectKeycloak(page, "/");
  await expectKeycloak(page, "/admin/");
});
