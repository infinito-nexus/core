const { test, expect } = require("@playwright/test");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { confirmKeycloakLogoutIfPrompted, gotoOnion } = require("./personas");
const { env, signIn } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("administrator: Presenton's own sign-out ends the platform session", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000)); // slowest step: the Keycloak round trip
  const appHost = new URL(env.appBaseUrl).host;

  await signIn(page, env.adminUsername, env.adminPassword);
  await gotoOnion(page, `${env.appBaseUrl}/settings`, { waitUntil: "domcontentloaded" });
  const signOut = page.getByRole("button", { name: "Sign out", exact: true });
  await signOut.first().click();
  await expect(signOut, "the section must add its own button to the one in the menu").toHaveCount(2);
  await signOut.last().click();
  await page.waitForURL((url) => url.host !== appHost, { timeout: resolveTimeout(60_000) });
  await confirmKeycloakLogoutIfPrompted(page);

  await gotoOnion(page, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
  expect(new URL(page.url()).host, "the next visit must ask for the platform login").not.toBe(appHost);
});
