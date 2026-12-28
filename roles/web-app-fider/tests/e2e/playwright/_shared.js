const { expect } = require("@playwright/test");
const { gotoOnion, requireDotenvValue } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const fiderBaseUrl = requireDotenvValue(process.env.FIDER_BASE_URL, "FIDER_BASE_URL").replace(/\/$/, "");

const SIGN_IN_CONTROL = ".c-modal-window .c-signin-control";

/**
 * Args:
 *   locator: Playwright page or frame locator on a Fider page that shows the header "Sign in" button; the call ends on the redirect to the identity provider.
 */
async function clickFiderSsoButton(locator) {
  const signInLink = locator
    .getByRole("button", { name: /sign in/i })
    .or(locator.getByRole("link", { name: /sign in/i }));

  await signInLink.first().waitFor({ state: "visible", timeout: resolveTimeout(30_000) });
  await signInLink.first().click();

  const ssoButton = locator.getByRole("link", { name: /continue with/i });

  await ssoButton.first().waitFor({ state: "visible", timeout: resolveTimeout(15_000) });
  // Fider keeps aria-disabled on the provider link while the modal renders, so the click is forced.
  await ssoButton.first().click({ force: true, timeout: resolveTimeout(30_000) });
}

/**
 * Args:
 *   page: Playwright page that ends on the open sign-in modal of the Fider board.
 */
async function openSignIn(page) {
  await gotoOnion(page, `${fiderBaseUrl}/`);
  const signIn = page.getByRole("button", { name: /sign in/i }).or(page.getByRole("link", { name: /sign in/i }));
  await signIn.first().waitFor({ state: "visible", timeout: resolveTimeout(30_000) });
  await signIn.first().click();
  await expect(page.locator(SIGN_IN_CONTROL), "the header sign-in must open the sign-in modal").toBeVisible({
    timeout: resolveTimeout(15_000),
  });
}

module.exports = { SIGN_IN_CONTROL, clickFiderSsoButton, fiderBaseUrl, openSignIn };
