const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");

const { requireDotenvValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { currentUser, openSignInForm, submitSignInForm } = require("./funkwhale-session");

test("biber: the e-mail address signs in to the account of the username", async ({ page }) => {
  skipUnlessServiceEnabled("ldap");
  test.setTimeout(resolveTimeout(180_000));

  const username = requireDotenvValue(process.env.BIBER_USERNAME, "BIBER_USERNAME");
  const password = requireDotenvValue(process.env.BIBER_PASSWORD, "BIBER_PASSWORD");
  await openSignInForm(page, username, password);
  await submitSignInForm(page, "biber", requireDotenvValue(process.env.BIBER_EMAIL, "BIBER_EMAIL"), password);

  const account = await currentUser(page);
  expect(account.username, "the directory names the account, not the text typed into the form").toBe(username);
});
