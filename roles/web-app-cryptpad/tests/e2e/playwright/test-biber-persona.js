const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { gotoOnion } = require("./personas");
const {
  application,
  copyShareLink,
  createDocument,
  destroyDocument,
  env,
  expectText,
  isPasswordPage,
  leavePlatform,
  openBiberAccount,
  openGate,
  signOut,
  unlockBiberAccount,
  visit,
  waitForDrive,
  withBiberAsUser,
  writeText,
} = require("./_shared");

function firstAnswer(page, pathname) {
  return page.waitForResponse((response) => new URL(response.url()).pathname === pathname, {
    timeout: resolveTimeout(120_000),
  });
}

async function expectStored(browser, writer, words) {
  const link = await copyShareLink(writer, "code");
  const second = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const reader = await second.newPage();
    await visit(reader, link, env.administrator);
    await expectText(application(reader), words);
  } finally {
    await second.close();
  }
}

for (const [name, address] of [
  ["main", env.baseUrl],
  ["sandbox", env.sandboxUrl],
]) {
  test(`biber: the ${name} address refuses a person without a CryptPad group`, async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    test.setTimeout(resolveTimeout(120_000)); // the Keycloak sign-in

    const [callback] = await Promise.all([
      firstAnswer(page, "/oauth2/callback"),
      openGate(page, `${address}/`, env.biber),
    ]);

    expect(callback.status(), "the gate refuses biber after a correct sign-in").toBe(403);
    expect(new URL(page.url()).pathname, "biber stays on the refusal").toBe("/oauth2/callback");
  });
}

test("biber: the user group opens the drive, and only administrators get the administration pages", async ({
  browser,
  page,
}) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(240_000)); // the first sign-in, which derives the keys of a new account

  await withBiberAsUser(browser, async () => {
    await openBiberAccount(page);
    await expect(
      application(page).locator(".cp-app-drive-container"),
      `${env.userGroupPath} opens the drive of biber`
    ).toBeVisible({ timeout: resolveTimeout(60_000) });

    const second = await page.context().newPage();
    for (const pathname of ["/admin/", "/install/"]) {
      const [answer] = await Promise.all([firstAnswer(second, pathname), gotoOnion(second, `${env.baseUrl}${pathname}`)]);
      expect([302, 403], `${pathname} is refused, or sent to the page where one asks for access`).toContain(
        answer.status()
      );
    }
    await second.close();

    await signOut(page);
  });
});

test("biber: an ended CryptPad session asks for the CryptPad password only and leads back", async ({
  browser,
  page,
}) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(240_000)); // two sign-ins, of which the first derives the keys of a new account

  await withBiberAsUser(browser, async () => {
    await openBiberAccount(page);
    await page.evaluate(() => localStorage.setItem("Session_JWT", "ended"));
    await gotoOnion(page, `${env.baseUrl}/drive/`);
    await unlockBiberAccount(page);
    await waitForDrive(page);
    await signOut(page);
  });
});

test("biber: after a sign-out that skips the menu of CryptPad the next person gets no drive, and the own document opens again for its writer", async ({
  browser,
  page,
}) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(420_000)); // four sign-ins, of which the first derives the keys of a new account

  await withBiberAsUser(browser, async () => {
    await openBiberAccount(page);
    await createDocument(page, "code");
    const app = application(page);
    const words = "Only the writer opens this one again.";
    await writeText(app, page, words);
    await expectStored(browser, page, words);
    const ownDocument = page.url();
    expect(ownDocument, "the address bar holds no key").toContain("#/3/");
    await leavePlatform(page);

    await openGate(page, `${env.baseUrl}/drive/`, env.administrator);
    await page.waitForURL(isPasswordPage, { timeout: resolveTimeout(60_000) });
    await leavePlatform(page);

    await openGate(page, ownDocument, env.biber);
    await page.waitForURL(isPasswordPage, { timeout: resolveTimeout(60_000) });
    await unlockBiberAccount(page);
    await expectText(app, words);
    await destroyDocument(page);
    await gotoOnion(page, `${env.baseUrl}/drive/`);
    await signOut(page);
  });
});
