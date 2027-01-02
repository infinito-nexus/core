const { expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, performKeycloakLoginForm } = require("./personas");

const env = {
  accessCookie: decodeDotenvQuotedValue(process.env.NOD_ACCESS_COOKIE || ""),
  accessToken: decodeDotenvQuotedValue(process.env.NOD_ACCESS_TOKEN || ""),
  adminEmail: decodeDotenvQuotedValue(process.env.ADMIN_EMAIL || ""),
  appBaseUrl: normalizeBaseUrl(process.env.APP_BASE_URL || ""),
  canonicalDomain: decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN || ""),
  n8nConnected: decodeDotenvQuotedValue(process.env.NOD_N8N_CONNECTED || ""),
  oidcIssuerUrl: normalizeBaseUrl(process.env.OIDC_ISSUER_URL || ""),
  ownerUsername: decodeDotenvQuotedValue(process.env.NOD_OWNER_USERNAME || ""),
  platformDomain: decodeDotenvQuotedValue(process.env.PLATFORM_DOMAIN || ""),
};

const personas = {
  administrator: {
    username: decodeDotenvQuotedValue(process.env.ADMIN_USERNAME || ""),
    password: decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD || ""),
  },
  biber: {
    username: decodeDotenvQuotedValue(process.env.BIBER_USERNAME || ""),
    password: decodeDotenvQuotedValue(process.env.BIBER_PASSWORD || ""),
  },
};

const KEYCLOAK_AUTH_RE = /openid-connect\/auth/;
const SESSION_PATH = "/api/session";

function owner() {
  return Object.values(personas).find((persona) => persona.username === env.ownerUsername);
}

async function expectKeycloakLogin(page, label) {
  await expect(page, label).toHaveURL(KEYCLOAK_AUTH_RE, { timeout: resolveTimeout(60_000) });
}

async function openApp(page, path) {
  return gotoOnion(page, `${env.appBaseUrl}${path}`, { waitUntil: "domcontentloaded" });
}

/**
 * Args:
 *   page: Playwright page without a Keycloak session.
 *   persona: { username, password } of the account to sign in with.
 *
 * Returns:
 *   the response that answered the first request to Nod after the sign-in.
 */
async function signIn(page, persona) {
  await openApp(page, "/");
  await expectKeycloakLogin(page, "an anonymous visit must land on the Keycloak login");
  await performKeycloakLoginForm(page, persona.username, persona.password);
  return openApp(page, "/");
}

/**
 * Args:
 *   page: Playwright page.
 *   path: path of Nod.
 *   headers: extra request headers.
 *
 * Returns:
 *   the first answer to a request that carries the cookies of the page.
 */
async function fetchApi(page, path, headers = {}) {
  return page.request.get(`${env.appBaseUrl}${path}`, {
    failOnStatusCode: false,
    headers,
    maxRedirects: 0,
    timeout: resolveTimeout(30_000),
  });
}

module.exports = {
  env,
  personas,
  SESSION_PATH,
  owner,
  expectKeycloakLogin,
  openApp,
  signIn,
  fetchApi,
};
