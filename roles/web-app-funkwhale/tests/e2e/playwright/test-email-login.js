const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");

const { requireDotenvValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { currentUser, openSignInForm, submitSignInForm } = require("./funkwhale-session");

test("biber: the e-mail address signs in to the same account as the username", async ({ page }) => {
  skipUnlessServiceEnabled("ldap");
  test.setTimeout(resolveTimeout(180_000));

  const username = requireDotenvValue(process.env.BIBER_USERNAME, "BIBER_USERNAME");
  const password = requireDotenvValue(process.env.BIBER_PASSWORD, "BIBER_PASSWORD");
  const accounts = [];
  for (const login of [username, requireDotenvValue(process.env.BIBER_EMAIL, "BIBER_EMAIL")]) {
    await openSignInForm(page, username, password);
    await submitSignInForm(page, "biber", login, password);
    accounts.push(await currentUser(page));
  }

  expect(accounts[1].username, "the directory names the account, not the text typed into the form").toBe(username);
  expect(accounts[1].id, "both sign-ins must reach one account").toBe(accounts[0].id);
});
