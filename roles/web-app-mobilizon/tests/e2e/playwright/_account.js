const { expect } = require("@playwright/test");

const { assertUnauthenticatedLanding, gotoOnion, inAppLogout, normalizeBaseUrl, requireDotenvValue } = require("./personas");
const { performKeycloakLogin } = require("./personas/utils/keycloak");
const { resolveTimeout } = require("./timeouts");
const { MAIN, SSO_PROVIDER } = require("./_shared");

const base = normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL"));
const canonicalDomain = requireDotenvValue(process.env.CANONICAL_DOMAIN, "CANONICAL_DOMAIN");
const adminEmail = requireDotenvValue(process.env.ADMIN_EMAIL, "ADMIN_EMAIL");
const adminPassword = requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD");
const adminUsername = requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME");
const ssoEnabled = process.env.SSO_SERVICE_ENABLED === "true";

const LOGIN_EMAIL = "#email";
const LOGIN_PASSWORD = "#password";
const LOGIN_SUBMIT = `${MAIN} form button[type=submit]`;
const USER_MENU = "#user-menu-button";
const ACCESS_TOKEN = "auth-access-token";
const CLEAN_UP_WAIT = 60_000;

let adminSession = null;

/**
 * Args:
 *   page: Playwright page that ends signed in as the platform administrator, through Keycloak when sso is on.
 */
async function signIn(page) {
  if (adminSession) {
    await gotoOnion(page, `${base}/about/instance`);
    await page.evaluate((items) => {
      for (const [key, value] of items) window.localStorage.setItem(key, value);
    }, adminSession);
    await gotoOnion(page, `${base}/`);
    await expect(page.locator(USER_MENU)).toBeVisible({ timeout: resolveTimeout(30_000) });
    return;
  }
  await gotoOnion(page, `${base}/login`);
  if (ssoEnabled) {
    await page.locator(SSO_PROVIDER).first().click({ timeout: resolveTimeout(30_000) });
    await performKeycloakLogin(page, adminUsername, adminPassword, canonicalDomain);
    await page.waitForFunction((key) => window.localStorage.getItem(key) !== null, ACCESS_TOKEN, {
      timeout: resolveTimeout(30_000),
    });
    await gotoOnion(page, `${base}/`);
  } else {
    const email = page.locator(LOGIN_EMAIL);
    const password = page.locator(LOGIN_PASSWORD);
    await expect(email).toBeEditable({ timeout: resolveTimeout(30_000) });
    await email.fill(adminEmail);
    await expect(password).toBeEditable({ timeout: resolveTimeout(10_000) });
    await password.fill(adminPassword);
    await page.locator(LOGIN_SUBMIT).click();
  }
  await expect(page.locator(USER_MENU)).toBeVisible({ timeout: resolveTimeout(30_000) });
  adminSession = await page.evaluate(() => Object.entries(window.localStorage));
}

/**
 * Args:
 *   page: signed-in page that ends signed out; the next signIn then opens a session of its own.
 */
async function signOut(page) {
  adminSession = null;
  await inAppLogout(page);
  await assertUnauthenticatedLanding(page, base);
}

/**
 * Args:
 *   page: signed-in page whose access token authorizes the call.
 *   query: GraphQL document.
 *   variables: GraphQL variables.
 */
async function graphql(page, query, variables = {}) {
  const body = await page.evaluate(
    async ([document, values, tokenKey]) => {
      const response = await fetch("/api", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          authorization: `Bearer ${localStorage.getItem(tokenKey)}`,
        },
        body: JSON.stringify({ query: document, variables: values }),
      });
      return response.json();
    },
    [query, variables, ACCESS_TOKEN],
  );
  expect(body.errors, JSON.stringify(body.errors)).toBeUndefined();
  return body.data;
}

/**
 * Args:
 *   page: signed-in page that founds the group when it is missing; returns the id of the group.
 *   name: short name of the group.
 *   title: name and summary of a new group.
 */
async function ensureGroup(page, name, title) {
  const held = await graphql(page, "query($name: String!) { group(preferredUsername: $name) { id } }", { name }).catch(() => ({ group: null }));
  if (held.group) {
    return held.group.id;
  }
  const made = await graphql(
    page,
    "mutation($name: String!, $title: String!) { createGroup(preferredUsername: $name, name: $title, summary: $title) { id } }",
    { name, title },
  );
  return made.createGroup.id;
}

/**
 * Args:
 *   page: signed-in page of the account that planned the events.
 *   events: ids of the events to delete; a failure is only logged, so it hides no failure of the test.
 */
async function removeEvents(page, events) {
  let timer;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("it took too long")), resolveTimeout(CLEAN_UP_WAIT));
  });
  const removed = events.map((event) => graphql(page, "mutation($event: ID!) { deleteEvent(eventId: $event) { id } }", { event }));
  try {
    const refused = (await Promise.race([Promise.allSettled(removed), deadline])).filter(({ status }) => status === "rejected");
    refused.forEach(({ reason }) => console.warn(`deleting an event failed: ${reason.message}`));
  } catch (error) {
    console.warn(`deleting the events failed: ${error.message}`);
  } finally {
    clearTimeout(timer);
  }
}

module.exports = {
  LOGIN_EMAIL,
  LOGIN_PASSWORD,
  LOGIN_SUBMIT,
  USER_MENU,
  adminEmail,
  adminPassword,
  adminUsername,
  base,
  ensureGroup,
  graphql,
  removeEvents,
  signIn,
  signOut,
  ssoEnabled,
};
