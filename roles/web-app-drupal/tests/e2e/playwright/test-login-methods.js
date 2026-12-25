const { randomUUID } = require("node:crypto");
const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");
const { gotoOnion } = require("./personas");
const {
  ACCOUNT_FORM,
  ACTION,
  LOCAL_FORM,
  PROVIDER_BUTTON,
  SAVE,
  SIGNED_IN,
  administrator,
  base,
  biber,
  openAccount,
  signInLocally,
  signInViaKeycloak,
  submitLocalForm,
  withSession,
} = require("./drupal-session");

test.use({ ignoreHTTPSErrors: true });

const REMOVED_SCRIPTS = ["/core/authorize.php", "/core/install.php", "/core/rebuild.php"];

test("guest: finds Keycloak and no local form while the platform sign-in is on", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");

  await withSession(browser, async (page) => {
    await gotoOnion(page, `${base}/user/login`);
    await expect(page.locator(PROVIDER_BUTTON)).toBeVisible(ACTION);
    await expect(page.locator(LOCAL_FORM), "the local form is kept for ?showcore").toHaveCount(0);
    await expect(page.getByRole("link", { name: "Reset your password" }), "Drupal holds no password to reset").toHaveCount(0);
  });
});

test("guest: finds the local form and no Keycloak while the platform sign-in is off", async ({ browser }) => {
  skipUnlessServiceDisabled("sso");

  await withSession(browser, async (page) => {
    await gotoOnion(page, `${base}/user/login`);
    await expect(page.locator(LOCAL_FORM)).toBeVisible(ACTION);
    await expect(page.locator(PROVIDER_BUTTON)).toHaveCount(0);
  });
});

test("administrator: the local account opens the administration without Keycloak", async ({ browser }) => {
  await withSession(browser, async (page) => {
    await signInLocally(page, administrator);
    const response = await gotoOnion(page, `${base}/admin/config`);
    expect(response.status(), "the local administrator must reach the administration").toBe(200);
  });
});

test("biber: a local password opens no way in beside Keycloak", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000)); // one provider sign-in, two local sign-ins and a save of the account form

  const local = { username: biber.username, password: randomUUID() };
  await withSession(browser, (page) => signInViaKeycloak(page, biber));
  await withSession(browser, async (page) => {
    await signInLocally(page, administrator);
    await openAccount(page, biber.username);
    const form = page.locator(ACCOUNT_FORM);
    await form.locator("input[name='pass[pass1]']").fill(local.password, ACTION);
    await form.locator("input[name='pass[pass2]']").fill(local.password, ACTION);
    await form.locator(SAVE).first().click(ACTION);
    await expect(page.getByText("The changes have been saved."), "the password must be stored").toBeVisible(ACTION);
  });

  await withSession(browser, async (page) => {
    const answer = page.waitForResponse((response) => response.request().method() === "POST", ACTION);
    await submitLocalForm(page, local);
    expect((await answer).status(), "the right password must be refused").toBe(403);
    await gotoOnion(page, `${base}/user/login`);
    await expect(page.locator(SIGNED_IN), "no session may stay open").toHaveCount(0);
  });

  await withSession(browser, (page) => signInViaKeycloak(page, biber));
});

test("guest: registers an account only where registration is on", async ({ browser }) => {
  await withSession(browser, async (page) => {
    const response = await gotoOnion(page, `${base}/user/register`);
    expect(response.status(), "the registration page must follow the login method").toBe(
      process.env.LOGIN_METHOD_REGISTRATION_ENABLED === "true" ? 200 : 403,
    );
  });
});

test("guest: reaches no installer", async ({ browser }) => {
  await withSession(browser, async (page) => {
    for (const script of REMOVED_SCRIPTS) {
      const response = await gotoOnion(page, `${base}${script}`);
      expect(response.status(), `${script} must not exist`).toBe(404);
    }
  });
});
