const { test, expect } = require("@playwright/test");
const { skipUnlessServiceDisabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion, inAppLogout } = require("./personas");
const { env, EDITOR, RUNS, USER_MENU } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("administrator: without the platform sign-in the local account reads the runs and opens the editor", async ({ browser }) => {
  skipUnlessServiceDisabled("sso");
  test.setTimeout(resolveTimeout(120_000)); // slowest step: loading the editor

  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    httpCredentials: { username: env.adminUsername, password: env.localPassword },
  });
  try {
    const page = await context.newPage();
    await gotoOnion(page, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
    await expect(page.locator("#state"), "the page must have read the runs").not.toHaveText(/Loading|cannot be read/);

    await page.getByRole("link", { name: "Open the editor", exact: true }).click();
    await page.locator("#node-dialog-login-username").fill(env.adminUsername);
    await page.locator("#node-dialog-login-password").fill(env.localPassword);
    await page.locator("#node-dialog-login-submit").click();
    await expect(page.locator("#red-ui-header-button-deploy")).toBeVisible({ timeout: resolveTimeout(60_000) });

    await page.locator(USER_MENU).click();
    await inAppLogout(page);
    await expect(page.locator("#node-dialog-login-username"), "the editor must ask for a new sign-in").toBeVisible({
      timeout: resolveTimeout(60_000),
    });
  } finally {
    await context.close();
  }
});

test("guest: a wrong password of the local account opens nothing", async ({ browser }) => {
  skipUnlessServiceDisabled("sso");
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    httpCredentials: { username: env.adminUsername, password: `${env.localPassword}x`, send: "always" },
  });
  try {
    const answer = await context.request.get(`${env.appBaseUrl}${RUNS}`, { timeout: resolveTimeout(30_000) });
    expect(answer.status()).toBe(401);
    const token = await context.request.post(`${env.appBaseUrl}${EDITOR}auth/token`, {
      form: {
        client_id: "node-red-editor",
        grant_type: "password",
        scope: "*",
        username: env.adminUsername,
        password: `${env.localPassword}x`,
      },
      timeout: resolveTimeout(30_000),
    });
    expect(token.ok(), "the editor must hand out no token for a wrong password").toBe(false);
  } finally {
    await context.close();
  }
});
