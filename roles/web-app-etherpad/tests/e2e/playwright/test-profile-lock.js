const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { requireDotenvValue } = require("./personas");
const { env, newPadName, padText, signIn, withBiberInGroup } = require("./_shared");

const lockedSelectors = JSON.parse(
  requireDotenvValue(process.env.PROFILE_LOCK_SELECTORS_JSON, "PROFILE_LOCK_SELECTORS_JSON"),
);

test.use({ ignoreHTTPSErrors: true });

test("biber: the user list of a pad shows the own name from Keycloak and locks it", async ({ browser, page }) => {
  skipUnlessServiceEnabled("sso");
  skipUnlessServiceEnabled("javascript");
  test.setTimeout(resolveTimeout(240_000));
  await withBiberInGroup(browser, env.userGroup, async () => {
    await signIn(page, env.biberUsername, env.biberPassword, `/p/${newPadName("lock")}`);
    await padText(page).waitFor({ state: "visible", timeout: resolveTimeout(60_000) });
    await page.locator('[data-key="showusers"] button').click({ timeout: resolveTimeout(30_000) });
    for (const [field, selector] of Object.entries(lockedSelectors)) {
      const input = page.locator(selector);
      await expect(input, `${field} MUST show the value from Keycloak`).toHaveValue(
        requireDotenvValue(process.env.BIBER_FULL_NAME, "BIBER_FULL_NAME"),
        { timeout: resolveTimeout(30_000) },
      );
      await expect(input, `${field} MUST be locked because the sign-in owns it`).not.toBeEditable({
        timeout: resolveTimeout(30_000),
      });
      await expect(input, `${field} MUST say why it is locked`).toHaveAttribute("title", /\S/, {
        timeout: resolveTimeout(30_000),
      });
    }
  });
});
