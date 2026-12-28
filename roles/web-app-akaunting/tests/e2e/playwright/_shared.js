const { expect } = require("@playwright/test");

const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, performKeycloakLoginForm, requireDotenvValue } = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { resolveTimeout } = require("./timeouts");

const base = normalizeBaseUrl(requireDotenvValue(process.env.AKAUNTING_BASE_URL, "AKAUNTING_BASE_URL")).replace(/\/$/, "");
const adminEmail = decodeDotenvQuotedValue(requireDotenvValue(process.env.AKAUNTING_ADMIN_EMAIL, "AKAUNTING_ADMIN_EMAIL"));
const adminPassword = decodeDotenvQuotedValue(requireDotenvValue(process.env.AKAUNTING_ADMIN_PASSWORD, "AKAUNTING_ADMIN_PASSWORD"));
const ssoUsername = decodeDotenvQuotedValue(requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME"));
const ssoPassword = decodeDotenvQuotedValue(requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD"));

const SIGN_IN_FORM = "form#auth";
const EMAIL = `${SIGN_IN_FORM} input[name="email"]`;
const PASSWORD = `${SIGN_IN_FORM} input[name="password"]`;
const SUBMIT = `${SIGN_IN_FORM} button[type="submit"]`;

function shown(selector) {
  return async (page) => {
    await expect(page.locator(selector).first()).toBeVisible({ timeout: resolveTimeout(10_000) });
  };
}

/**
 * Args:
 *   page: Playwright page that ends on Akaunting's own sign-in form, passing Keycloak first when oauth2-proxy gates the app.
 */
async function openSignIn(page) {
  await forgetSessions(page.context());
  await gotoOnion(page, `${base}/auth/login`);
  if (page.url().includes("openid-connect/auth")) {
    await performKeycloakLoginForm(page, ssoUsername, ssoPassword);
    await expect.poll(() => page.url(), { timeout: resolveTimeout(90_000) }).toContain(base);
    await gotoOnion(page, `${base}/auth/login`);
  }
  await shown(EMAIL)(page);
}

/**
 * Args:
 *   page: Playwright page that ends signed in as the administrator the role provisions.
 */
async function signIn(page) {
  await openSignIn(page);
  await expect(page.locator(EMAIL)).toBeEditable({ timeout: resolveTimeout(10_000) });
  await page.locator(EMAIL).fill(adminEmail);
  await expect(page.locator(PASSWORD)).toBeEditable({ timeout: resolveTimeout(10_000) });
  await page.locator(PASSWORD).fill(adminPassword);
  await page.locator(SUBMIT).click({ timeout: resolveTimeout(30_000) });
  await expect
    .poll(() => page.url(), { timeout: resolveTimeout(60_000), message: "the native sign-in must leave /auth/login" })
    .not.toContain("/auth/login");
}

module.exports = { EMAIL, SIGN_IN_FORM, SUBMIT, base, openSignIn, shown, signIn };
