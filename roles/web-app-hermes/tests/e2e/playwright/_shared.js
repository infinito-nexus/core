const { expect } = require("@playwright/test");

const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, performKeycloakLogin } = require("./personas");
const { isServiceEnabled, skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const env = {
  baseUrl: normalizeBaseUrl(process.env.HERMES_BASE_URL || ""),
  canonicalDomain: decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN || ""),
  platformDomain: decodeDotenvQuotedValue(process.env.DOMAIN_PRIMARY || ""),
  apiServerKey: decodeDotenvQuotedValue(process.env.HERMES_API_SERVER_KEY || ""),
  adminUsername: decodeDotenvQuotedValue(process.env.ADMIN_USERNAME || ""),
  adminPassword: decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD || ""),
  biberUsername: decodeDotenvQuotedValue(process.env.BIBER_USERNAME || ""),
  biberPassword: decodeDotenvQuotedValue(process.env.BIBER_PASSWORD || ""),
  webuiPassword: decodeDotenvQuotedValue(process.env.HERMES_WEBUI_PASSWORD || ""),
};

const COMPOSER = "[data-slot='composer-root']";
const FIRST_RUN = "[data-slot='discovery-splash']";
const ONBOARDING = ".onboarding-v2";
const FIRST_RUN_MARKS = "hermes.desktop.guidance.v1";

async function beforeEach() {}

/**
 * Args:
 *   page: Playwright page, with or without a Keycloak session.
 *   path: Webapp path to open.
 */
async function openBehindProxy(page, path) {
  skipUnlessServiceEnabled("webui");
  await gotoOnion(page, `${env.baseUrl}${path}`);
  if (!isServiceEnabled("sso") || !(await page.locator("#kc-form-login").isVisible())) return;
  await performKeycloakLogin(page, env.adminUsername, env.adminPassword, env.canonicalDomain);
  await gotoOnion(page, `${env.baseUrl}${path}`);
}

/**
 * Args:
 *   page: Playwright page, with or without a Keycloak session.
 */
async function openSignIn(page) {
  await openBehindProxy(page, "/login");
  await expect(page.locator(".provider-list")).toBeVisible({ timeout: resolveTimeout(60_000) });
}

/**
 * Args:
 *   page: signed-in Playwright page.
 *
 * Returns:
 *   The field a person writes in, once no first-run layer covers it.
 */
async function openTalk(page) {
  const field = page.locator(`${COMPOSER} [contenteditable='true']`).filter({ visible: true }).first();
  await page
    .locator(`${COMPOSER}, ${FIRST_RUN}`)
    .first()
    .waitFor({ state: "attached", timeout: resolveTimeout(120_000) });
  await expect
    .poll(
      async () => {
        if (await page.locator(FIRST_RUN).count()) await page.keyboard.press("Escape");
        const stored = await page.evaluate((key) => localStorage.getItem(key), FIRST_RUN_MARKS);
        if (stored === null) return false;
        const marks = JSON.parse(stored);
        return Boolean(marks.firstTimeSplash && marks.renameSplash);
      },
      { message: "the first-run layers must be settled", timeout: resolveTimeout(60_000) },
    )
    .toBe(true);
  await expect(page.locator(`${FIRST_RUN}, ${ONBOARDING}`).filter({ visible: true })).toHaveCount(0, {
    timeout: resolveTimeout(60_000),
  });
  await expect(field).toBeVisible({ timeout: resolveTimeout(60_000) });
  return field;
}

/**
 * Args:
 *   page: Playwright page, with or without a Keycloak session.
 *
 * Returns:
 *   The field a person writes in.
 */
async function signIn(page) {
  await openSignIn(page);
  const form = page.locator("form.provider-form");
  const password = form.locator("input[name='password']");
  await form.locator("input[name='username']").fill(env.adminUsername);
  await expect(password).toBeEditable({ timeout: resolveTimeout(60_000) });
  await password.fill(env.webuiPassword);
  await form.locator("button[type='submit']").click();
  return openTalk(page);
}

module.exports = { COMPOSER, env, beforeEach, openSignIn, openTalk, signIn };
