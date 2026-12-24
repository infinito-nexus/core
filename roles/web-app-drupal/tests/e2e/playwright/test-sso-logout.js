const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { confirmKeycloakLogoutIfPrompted, gotoOnion } = require("./personas");
const { ACTION, PROVIDER_BUTTON, SIGNED_IN, base, biber, signInViaKeycloak, withSession } = require("./drupal-session");

test.use({ ignoreHTTPSErrors: true });

test("biber: the Log out link ends the session of Drupal and the one of Keycloak", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000)); // one provider sign-in, one sign-out and one refused return

  await withSession(browser, async (page) => {
    await signInViaKeycloak(page, biber);
    await gotoOnion(page, `${base}/`);
    await page.getByRole("link", { name: "Log out" }).first().click(ACTION);
    await page.waitForLoadState("networkidle", { timeout: resolveTimeout(30_000) }).catch(() => {});
    await confirmKeycloakLogoutIfPrompted(page);

    await expect
      .poll(
        async () => {
          await gotoOnion(page, `${base}/`);
          return page.locator(SIGNED_IN).count();
        },
        { message: "Drupal must treat biber as a guest again", ...ACTION },
      )
      .toBe(0);

    await gotoOnion(page, `${base}/user/login`);
    await page.locator(PROVIDER_BUTTON).click(ACTION);
    await expect(
      page.locator("input#username"),
      "Keycloak must ask for the password again, which it does only once its own session is closed",
    ).toBeVisible(ACTION);
  });
});
