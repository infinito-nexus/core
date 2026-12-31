const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("../timeouts");
const { skipUnlessAddonEnabled } = require("../addon-gating");
const { skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("../service-gating");
const shared = require("../_shared");
const { apiFetchOnion, decodeDotenvQuotedValue } = require("../personas");

test.use({ ignoreHTTPSErrors: true });

test.beforeEach(shared.beforeEach);

test("biber: signs in via the ldap-authentication addon and lands on the Jellyfin home", async ({ page }) => {
  skipUnlessAddonEnabled("ldap-authentication");
  skipUnlessServiceEnabled("ldap");
  skipUnlessServiceDisabled("sso");
  test.setTimeout(resolveTimeout(60_000));
  expect(shared.env.biberUsername, "BIBER_USERNAME must be set").toBeTruthy();
  expect(shared.env.biberPassword, "BIBER_PASSWORD must be set").toBeTruthy();

  await shared.signInViaLdap(page, shared.env.biberUsername, shared.env.biberPassword, "biber-ldap");
  await expect(page.locator("body")).toContainText(/home|library|media|jellyfin/i, { timeout: resolveTimeout(60_000) });
  const user = await shared.sessionUser(page, "biber-ldap");
  expect(user.Name, "the Jellyfin account the LDAP plugin signs biber into must carry the directory login attribute").toBe(shared.env.biberUsername);
  await shared.logout(page, "biber-ldap");
});

test("addon ldap-authentication: the LDAP plugin holds the configured search filter and password attribute", async ({ page }) => {
  skipUnlessAddonEnabled("ldap-authentication");
  skipUnlessServiceEnabled("ldap");
  test.setTimeout(resolveTimeout(60_000));
  const passwordAttribute = decodeDotenvQuotedValue(process.env.LDAP_PASSWORD_ATTRIBUTE);
  const searchFilter = decodeDotenvQuotedValue(process.env.LDAP_SEARCH_FILTER);
  expect(passwordAttribute, "LDAP_PASSWORD_ATTRIBUTE must be set").toBeTruthy();
  expect(searchFilter, "LDAP_SEARCH_FILTER must be set").toBeTruthy();

  const { plugin, headers } = await shared.directoryPlugin(page);
  expect(plugin, "the LDAP Authentication plugin must be installed").toBeTruthy();

  const configuration = await apiFetchOnion(page.request, `${shared.env.jellyfinBaseUrl}/Plugins/${plugin.Id}/Configuration`, {
    method: "GET",
    headers,
  });
  expect(configuration.status(), "GET /Plugins/{id}/Configuration must answer for the administrator").toBe(200);
  const settings = await configuration.json();
  expect(settings.LdapPasswordAttribute, "LdapPasswordAttribute must name the directory password attribute").toBe(passwordAttribute);
  expect(settings.LdapSearchFilter, "LdapSearchFilter must admit exactly the users this login method is meant for").toBe(searchFilter);
});
