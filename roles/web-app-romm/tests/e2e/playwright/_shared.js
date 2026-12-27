const { createHash } = require("crypto");
const { expect } = require("@playwright/test");

const {
  decodeDotenvQuotedValue,
  gotoOnion,
  normalizeBaseUrl,
  performKeycloakLoginForm,
  requireDotenvValue,
} = require("./personas");
const { isServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const env = {
  baseUrl: normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL")).replace(/\/$/, ""),
  canonicalDomain: requireDotenvValue(process.env.CANONICAL_DOMAIN, "CANONICAL_DOMAIN"),
  issuerUrl: decodeDotenvQuotedValue(process.env.OIDC_ISSUER_URL).replace(/\/$/, ""),
  uploads: requireDotenvValue(process.env.LIBRARY_UPLOADS_ENABLED, "LIBRARY_UPLOADS_ENABLED") === "true",
};

const administrator = {
  username: requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME"),
  password: requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD"),
};

const biber = {
  username: requireDotenvValue(process.env.BIBER_USERNAME, "BIBER_USERNAME"),
  password: requireDotenvValue(process.env.BIBER_PASSWORD, "BIBER_PASSWORD"),
};

const breakglass = {
  username: requireDotenvValue(process.env.BREAKGLASS_USERNAME, "BREAKGLASS_USERNAME"),
  password: requireDotenvValue(process.env.BREAKGLASS_PASSWORD, "BREAKGLASS_PASSWORD"),
};

const game = {
  title: "Libbet and the Magic Floor",
  author: "Damian Yerrick",
  licence: "zlib",
  url: "https://github.com/pinobatch/libbet/releases/download/v0.08/libbet.gb",
  sha256: "3607412031c8287cf878299ce96e581e85b852dde703806343b95576fa3ff1a9",
  fileName: "libbet.gb",
  platform: "Game Boy",
  platformSlug: "gb",
};

const ACCOUNT_MENU = "[data-user-menu-trigger]";
const USERNAME = "form input[name='username']";
const PASSWORD = "form input[name='password']";

/**
 * Args:
 *   page: Playwright page that shows RomM's own password form.
 *   person: the username and password to fill in.
 */
async function submitPasswordForm(page, person) {
  await expect(page.locator(USERNAME)).toBeEditable({ timeout: resolveTimeout(30_000) });
  await page.locator(USERNAME).fill(person.username);
  await page.locator(PASSWORD).fill(person.password);
  await page.locator("form", { has: page.locator("input[name='password']") }).locator("button[type='submit']").click();
}

/**
 * Args:
 *   page: Playwright page that ends on Keycloak's sign-in form.
 */
async function openKeycloak(page) {
  await gotoOnion(page, `${env.baseUrl}/`);
  await expect
    .poll(() => page.url(), {
      timeout: resolveTimeout(60_000),
      message: "RomM must hand the sign-in to Keycloak by itself",
    })
    .toContain(`${env.issuerUrl}/protocol/openid-connect/auth`);
}

/**
 * Args:
 *   page: Playwright page that ends signed in, through Keycloak while sso is on and through RomM's own form otherwise.
 *   person: the username and password of the account.
 */
async function signIn(page, person) {
  if (isServiceEnabled("sso")) {
    await openKeycloak(page);
    await performKeycloakLoginForm(page, person.username, person.password);
  } else {
    await gotoOnion(page, `${env.baseUrl}/login`);
    await submitPasswordForm(page, person);
  }
  await expect(page.locator(ACCOUNT_MENU).first()).toBeVisible({ timeout: resolveTimeout(60_000) });
}

/**
 * Args:
 *   page: signed-in Playwright page.
 *
 * Returns:
 *   The header that carries its CSRF token, empty without one.
 */
async function csrfHeaders(page) {
  const token = (await page.context().cookies(env.baseUrl)).find((cookie) => cookie.name === "romm_csrftoken");
  return token ? { "x-csrftoken": token.value } : {};
}

/**
 * Args:
 *   page: signed-in Playwright page; the request carries its session and CSRF token.
 *   method: HTTP verb.
 *   path: path below /api.
 *   data: JSON body, or undefined.
 */
async function api(page, method, path, data) {
  return page.request.fetch(`${env.baseUrl}/api${path}`, { method, data, headers: await csrfHeaders(page) });
}

/**
 * Args:
 *   page: signed-in Playwright page; the request carries its session and CSRF token.
 *   path: path below /api.
 *   form: fields to change.
 */
async function putForm(page, path, form) {
  return page.request.put(`${env.baseUrl}/api${path}`, { form, headers: await csrfHeaders(page) });
}

/**
 * Args:
 *   page: Playwright page that ends signed in as the break-glass account.
 */
async function signInWithBreakglass(page) {
  await gotoOnion(page, `${env.baseUrl}/login?bypass_autologin=true`);
  await submitPasswordForm(page, breakglass);
  await expect(page.locator(ACCOUNT_MENU).first()).toBeVisible({ timeout: resolveTimeout(60_000) });
}

/**
 * Args:
 *   page: signed-in Playwright page.
 *
 * Returns:
 *   The ids of the platforms in the library.
 */
async function platformIds(page) {
  const response = await api(page, "GET", "/platforms");
  expect(response.status(), "a signed-in person must be able to read the platforms").toBe(200);
  return (await response.json()).map((platform) => platform.id);
}

/**
 * Args:
 *   page: Playwright page of a person who may delete platforms.
 *   known: ids of the platforms to keep.
 */
async function removeNewPlatforms(page, known) {
  for (const id of await platformIds(page)) {
    if (known.includes(id)) continue;
    const response = await api(page, "DELETE", `/platforms/${id}`);
    expect(response.ok(), "a platform of the test must be removable again").toBe(true);
  }
}

/**
 * Args:
 *   page: signed-in Playwright page.
 *
 * Returns:
 *   The library entries of the test game.
 */
async function findGame(page) {
  const response = await api(page, "GET", "/roms?search_term=libbet");
  expect(response.status(), "a signed-in person must be able to read the library").toBe(200);
  return (await response.json()).items.filter((rom) => rom.fs_name === game.fileName);
}

/**
 * Args:
 *   page: Playwright page of a person who may delete games.
 */
async function removeGame(page) {
  const ids = (await findGame(page)).map((rom) => rom.id);
  if (ids.length === 0) return;
  const response = await api(page, "POST", "/roms/delete", { roms: ids, delete_from_fs: ids });
  expect(response.status(), "the test game must be removable again").toBe(200);
}

/**
 * Exception: Playwright's request context sends this through the Tor proxy of an onion pass, and the private Tor network of the CI has no exit to GitHub.
 *
 * Returns:
 *   The bytes of the test game, checked against the pinned digest.
 */
async function downloadGame() {
  const response = await fetch(game.url, { signal: AbortSignal.timeout(resolveTimeout(60_000)) });
  expect(response.status, `${game.url} must be reachable`).toBe(200);
  const bytes = Buffer.from(await response.arrayBuffer());
  expect(createHash("sha256").update(bytes).digest("hex"), "the test game must match its pinned digest").toBe(game.sha256);
  return bytes;
}

/**
 * Args:
 *   cleanup: promise of the clean-up.
 *
 * Returns:
 *   A promise that settles with the clean-up and rejects after its deadline.
 */
function withDeadline(cleanup) {
  let timer;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("the clean-up exceeded its deadline")), resolveTimeout(60_000));
  });
  return Promise.race([cleanup, deadline]).finally(() => clearTimeout(timer));
}

module.exports = {
  ACCOUNT_MENU,
  PASSWORD,
  administrator,
  api,
  biber,
  breakglass,
  downloadGame,
  env,
  findGame,
  game,
  openKeycloak,
  platformIds,
  putForm,
  removeGame,
  removeNewPlatforms,
  signIn,
  signInWithBreakglass,
  withDeadline,
};
