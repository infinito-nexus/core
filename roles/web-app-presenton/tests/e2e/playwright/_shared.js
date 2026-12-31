const zlib = require("node:zlib");
const { expect } = require("@playwright/test");
const { isServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const {
  decodeDotenvQuotedValue,
  gotoOnion,
  hostnameOf,
  isOnionCanonical,
  normalizeBaseUrl,
  performKeycloakLogin,
} = require("./personas");

const env = {
  appBaseUrl: normalizeBaseUrl(process.env.APP_BASE_URL),
  canonicalDomain: decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN),
  domainPrimary: decodeDotenvQuotedValue(process.env.DOMAIN_PRIMARY),
  oidcIssuerUrl: normalizeBaseUrl(process.env.OIDC_ISSUER_URL),
  adminUsername: decodeDotenvQuotedValue(process.env.ADMIN_USERNAME),
  adminPassword: decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
  biberUsername: decodeDotenvQuotedValue(process.env.BIBER_USERNAME),
  biberPassword: decodeDotenvQuotedValue(process.env.BIBER_PASSWORD),
};

const STATUS = "/api/v1/auth/status";
const PRESENTATIONS = "/api/v1/ppt/presentation";
const USERS = "/api/v1/admin/users";

/**
 * Args:
 *   page: a page that shows the app, so the request carries its session.
 *   method: HTTP method.
 *   path: path on the app's own host.
 *   body: JSON body, or undefined for none.
 *
 * Returns:
 *   `{ status, json }`; json is null when the answer is no JSON.
 */
async function callApi(page, method, path, body) {
  return page.evaluate(
    async (sent) => {
      const response = await fetch(sent.path, {
        method: sent.method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(sent.body),
      });
      return { status: response.status, json: await response.json().catch(() => null) };
    },
    { method, path, body },
  );
}

/**
 * Without the gate, Presenton loads the same address again after the sign-in,
 * so the test waits for the load and not for a change of the address.
 *
 * Args:
 *   page: a page without a session.
 *   username: name of the account.
 *   password: password of the account.
 *
 * Returns:
 *   Presenton's own answer about the session.
 */
async function signIn(page, username, password) {
  await gotoOnion(page, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
  if (isServiceEnabled("sso")) {
    await performKeycloakLogin(page, username, password, env.canonicalDomain);
  } else {
    await page.getByPlaceholder("Username").fill(username);
    await page.getByPlaceholder("Enter your password").fill(password);
    await Promise.all([
      page.waitForEvent("domcontentloaded", { timeout: resolveTimeout(30_000) }),
      page.getByRole("button", { name: "Sign in", exact: true }).click(),
    ]);
  }
  const { json } = await callApi(page, "GET", STATUS);
  expect(json.authenticated, `${username} must be signed in to Presenton`).toBe(true);
  expect(json.username.toLowerCase(), "the session must belong to the person who signed in").toBe(username.toLowerCase());
  return json;
}

async function createPresentation(page, content) {
  const { status, json } = await callApi(page, "POST", `${PRESENTATIONS}/create`, { content, n_slides: 1, language: "English" });
  expect(status, `creating a presentation answered ${JSON.stringify(json)}`).toBe(200);
  return json.id;
}

/**
 * A failed clean-up only warns, so it never hides the result of the test.
 *
 * Args:
 *   label: what is removed.
 *   removal: the promise of the running removal.
 */
async function cleanUp(label, removal) {
  const deadline = new Promise((_, reject) => setTimeout(reject, resolveTimeout(15_000), new Error("timed out")));
  try {
    await Promise.race([removal, deadline]);
  } catch (error) {
    console.warn(`removing ${label} failed: ${error}`);
  }
}

async function removeViaApi(page, path) {
  const { status } = await callApi(page, "DELETE", path);
  if (status >= 300 && status !== 404) throw new Error(`HTTP ${status}`);
}

const removePresentation = (page, id) => cleanUp(`presentation ${id}`, removeViaApi(page, `${PRESENTATIONS}/${id}`));
const removeAccount = (page, id) => cleanUp(`account ${id}`, removeViaApi(page, `${USERS}/${id}`));

/**
 * Args:
 *   file: the bytes of a ZIP archive, the container format of a PPTX file.
 *
 * Returns:
 *   The unpacked entries by name.
 */
function unzip(file) {
  const entries = new Map();
  const end = file.lastIndexOf(Buffer.from("PK\x05\x06"));
  let at = file.readUInt32LE(end + 16);
  for (let left = file.readUInt16LE(end + 10); left > 0; left -= 1) {
    const nameEnd = at + 46 + file.readUInt16LE(at + 28);
    const local = file.readUInt32LE(at + 42);
    const start = local + 30 + file.readUInt16LE(local + 26) + file.readUInt16LE(local + 28);
    const packed = file.subarray(start, start + file.readUInt32LE(at + 20));
    const deflated = file.readUInt16LE(at + 10) === 8;
    entries.set(file.toString("utf8", at + 46, nameEnd), deflated ? zlib.inflateRawSync(packed) : packed);
    at = nameEnd + file.readUInt16LE(at + 30) + file.readUInt16LE(at + 32);
  }
  return entries;
}

/**
 * Args:
 *   context: the browser context to watch.
 *
 * Returns:
 *   A function that lists the hosts asked so far that are neither on the
 *   platform's own domain nor its identity provider.
 */
function watchForeignHosts(context) {
  const hosts = new Set();
  context.on("request", (request) => hosts.add(hostnameOf(request.url())));
  const platform = isOnionCanonical() ? env.canonicalDomain.split(".").slice(-2).join(".") : env.domainPrimary;
  const own = (host) =>
    host === "" ||
    host === env.canonicalDomain ||
    host === hostnameOf(env.oidcIssuerUrl) ||
    host === platform ||
    host.endsWith(`.${platform}`);
  return () => [...hosts].filter((host) => !own(host));
}

module.exports = {
  env,
  STATUS,
  PRESENTATIONS,
  USERS,
  callApi,
  signIn,
  createPresentation,
  cleanUp,
  removePresentation,
  removeAccount,
  unzip,
  watchForeignHosts,
};
