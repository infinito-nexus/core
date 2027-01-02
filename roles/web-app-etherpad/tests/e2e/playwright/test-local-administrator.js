const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { isServiceEnabled, skipUnlessServiceDisabled } = require("./service-gating");
const { apiGetOnion, gotoOnion } = require("./personas");
const { env, expectAdministration, expectLine, newPadName, writeLine } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("local-administrator: the password opens a pad and the administration page only without single sign-on", async ({
  browser,
}) => {
  test.setTimeout(resolveTimeout(180_000));
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    httpCredentials: { username: env.adminUsername, password: env.adminPassword, send: "always" },
  });
  try {
    const response = await apiGetOnion(context.request, `${env.baseUrl}/admin-auth/`, {
      maxRedirects: 0,
      failOnStatusCode: false,
      timeout: resolveTimeout(30_000),
    });
    if (isServiceEnabled("sso")) {
      expect(response.status(), "The public address MUST NOT accept the local password").not.toBe(200);
      return;
    }
    expect(response.status(), "The local administrator MUST get an administrator session").toBe(200);
    const page = await context.newPage();
    const reader = await context.newPage();
    const pad = `${env.baseUrl}/p/${newPadName("local")}`;
    await gotoOnion(page, pad);
    await writeLine(page, "line of the local administrator");
    await gotoOnion(reader, pad);
    await expectLine(reader, "line of the local administrator", "A second page MUST read the text of the pad");
    await expectAdministration(page);
  } finally {
    await context.close();
  }
});

test("local-administrator: the page of a visitor leads to the question for the password and on to the pads", async ({
  browser,
}) => {
  skipUnlessServiceDisabled("sso");
  test.setTimeout(resolveTimeout(120_000));
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    httpCredentials: { username: env.adminUsername, password: env.adminPassword },
  });
  try {
    const page = await context.newPage();
    const response = await gotoOnion(page, `${env.baseUrl}/`);
    expect(response.status(), "The start page MUST stay closed to a visitor").toBe(401);
    await page.getByRole("link", { name: "Sign in" }).click();
    await expect(page.locator("#go2Name"), "The password MUST open the start page").toBeVisible({
      timeout: resolveTimeout(60_000),
    });
  } finally {
    await context.close();
  }
});

test("local-administrator: a wrong password is refused", async ({ browser }) => {
  skipUnlessServiceDisabled("sso");
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    httpCredentials: { username: env.adminUsername, password: "wrong", send: "always" },
  });
  try {
    const response = await apiGetOnion(context.request, `${env.baseUrl}/admin-auth/`, {
      failOnStatusCode: false,
      timeout: resolveTimeout(30_000),
    });
    expect(response.status()).toBe(401);
  } finally {
    await context.close();
  }
});
