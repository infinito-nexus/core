const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { requireDotenvValue } = require("./personas");
const {
  ACCOUNT_FORM,
  ACTION,
  administrator,
  biber,
  openAccount,
  signInLocally,
  signInViaKeycloak,
  withSession,
} = require("./drupal-session");

test.use({ ignoreHTTPSErrors: true });

const catalogue = JSON.parse(requireDotenvValue(process.env.PROFILE_LOCK_I18N_JSON, "PROFILE_LOCK_I18N_JSON"));
const lockedSelectors = JSON.parse(
  requireDotenvValue(process.env.PROFILE_LOCK_SELECTORS_JSON, "PROFILE_LOCK_SELECTORS_JSON"),
);

test("administrator: the roles that groups give are locked on the account of a person from Keycloak, also for a direct save", async ({
  browser,
}) => {
  skipUnlessServiceEnabled("sso");
  skipUnlessServiceEnabled("javascript");
  test.setTimeout(resolveTimeout(180_000)); // one provider sign-in, one local sign-in and two renders of the form

  await withSession(browser, (page) => signInViaKeycloak(page, biber));

  await withSession(browser, async (page) => {
    await signInLocally(page, administrator);
    await openAccount(page, biber.username);
    for (const [role, selector] of Object.entries(lockedSelectors)) {
      const field = page.locator(selector);
      await expect(field, `the group decides about ${role}`).toBeDisabled(ACTION);
      await expect(field, `${role} must tell why it is locked`).toHaveAttribute("title", catalogue.en.locked, ACTION);
      await expect(field, `${role} must tell it without a mouse too`).toHaveAccessibleDescription(/Keycloak/, ACTION);
    }

    const form = await page.locator(ACCOUNT_FORM).evaluate((element) => ({
      action: element.action,
      fields: Object.fromEntries(new FormData(element).entries()),
    }));
    const saved = await page.request.post(form.action, {
      form: { ...form.fields, "roles[administrator]": "administrator", "roles[content_editor]": "content_editor", op: "Save" },
      maxRedirects: 0,
    });
    expect(saved.status(), "Drupal must accept the save itself, a refused one shows the form again").toBe(303);

    await openAccount(page, biber.username);
    for (const [role, selector] of Object.entries(lockedSelectors)) {
      await expect(page.locator(selector), `a direct save must not give ${role}`).not.toBeChecked(ACTION);
    }
  });
});

test("administrator: the local administrator account carries no lock", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  skipUnlessServiceEnabled("javascript");

  await withSession(browser, async (page) => {
    await signInLocally(page, administrator);
    await openAccount(page, administrator.username);
    for (const selector of Object.values(lockedSelectors)) {
      await expect(page.locator(selector)).toHaveCount(0);
    }
  });
});
