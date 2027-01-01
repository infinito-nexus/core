const fs = require("node:fs");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { expect } = require("@playwright/test");
const { apiGetOnion, gotoOnion } = require("../personas");
const { resolveTimeout } = require("../timeouts");

const PEERTUBE_ROLE_ADMINISTRATOR = 0;
const PEERTUBE_ROLE_USER = 2;
const VIDEO_STATE_PUBLISHED = 1;
const VIDEO_PRIVACY_PUBLIC = 1;
const TOO_MANY_REQUESTS = 429;
const SIGN_IN_REQUESTS = 30;
const REQUEST_MS = 60_000;
const TRANSCODE_ONCE_MS = 180_000;

const accessTokens = new Map();

async function outsideRateLimit(send) {
  const response = await send();
  if (response.status() !== TOO_MANY_REQUESTS) return response;
  await sleep(Number(response.headers()["retry-after"]) * 1_000);
  return send();
}

function openOutsideRateLimit(page, url) {
  return outsideRateLimit(async () => {
    const refused = [];
    const collect = (response) => {
      if (response.status() === TOO_MANY_REQUESTS && response.request().method() === "GET") refused.push(response);
    };
    page.on("response", collect);
    const opened = await gotoOnion(page, url);
    await page.waitForLoadState("networkidle").catch(() => {});
    page.off("response", collect);
    return refused.length > 0 ? refused[0] : opened;
  });
}

/**
 * Args:
 *   page: Playwright page to navigate; its request context shares the address PeerTube counts API requests by.
 *   baseUrl: the PeerTube base URL.
 *   route: path of the page, opened once the API rate limit has room for the requests of a whole sign-in.
 *   open: callback that navigates the page to an address.
 *
 * Returns: what open resolves to.
 */
async function gotoWithinRateLimit(page, baseUrl, route, open = gotoOnion) {
  const configUrl = `${baseUrl}/api/v1/config`;
  await expect
    .poll(async () => Number((await apiGetOnion(page.request, configUrl)).headers()["x-ratelimit-remaining"]), {
      intervals: [1_000],
      timeout: resolveTimeout(30_000),
      message: `PeerTube must have ${SIGN_IN_REQUESTS} requests of its API rate limit left before ${route} opens`,
    })
    .toBeGreaterThanOrEqual(SIGN_IN_REQUESTS);
  return open(page, `${baseUrl}${route}`);
}

function signedInRequest(request, token, method, url, options) {
  return outsideRateLimit(() =>
    request.fetch(url, {
      ...options,
      method,
      headers: { ...options.headers, Authorization: `Bearer ${token}` },
      timeout: resolveTimeout(REQUEST_MS),
    }),
  ).catch((error) => {
    throw new Error(`${method} ${new URL(url).pathname} got no answer: ${error.name}`);
  });
}

async function requestPasswordToken(request, baseUrl, username, password) {
  const client = await outsideRateLimit(() =>
    request.get(`${baseUrl}/api/v1/oauth-clients/local`, { timeout: resolveTimeout(30_000) }),
  );
  expect(client.ok(), `GET ${baseUrl}/api/v1/oauth-clients/local answered ${client.status()}`).toBe(true);
  const { client_id: clientId, client_secret: clientSecret } = await client.json();
  return outsideRateLimit(() =>
    request.post(`${baseUrl}/api/v1/users/token`, {
      form: { client_id: clientId, client_secret: clientSecret, grant_type: "password", username, password },
      timeout: resolveTimeout(30_000),
    }),
  );
}

async function passwordAccessToken(request, baseUrl, username, password) {
  if (accessTokens.has(username)) return accessTokens.get(username);
  const token = await requestPasswordToken(request, baseUrl, username, password);
  expect(token.ok(), `token request of ${username} answered ${token.status()}`).toBe(true);
  accessTokens.set(username, (await token.json()).access_token);
  return accessTokens.get(username);
}

async function peertubeAccountOf(request, baseUrl, accessToken, username) {
  const response = await outsideRateLimit(() =>
    request.get(`${baseUrl}/api/v1/users?search=${encodeURIComponent(username)}&count=100`, {
      headers: { Authorization: `Bearer ${accessToken}` },
      timeout: resolveTimeout(30_000),
    }),
  );
  expect(response.ok(), `GET ${baseUrl}/api/v1/users answered ${response.status()}`).toBe(true);
  const { data } = await response.json();
  const account = (data || []).find((candidate) => candidate.username === username);
  expect(account, `PeerTube MUST hold an account named "${username}" after its OIDC login`).toBeTruthy();
  return account;
}

const fixture = (name) => fs.readFileSync(path.join(__dirname, "..", "fixtures", "video", name));

async function uploadFilm(request, baseUrl, token, { channelId, name, file }) {
  const uploaded = await signedInRequest(request, token, "POST", `${baseUrl}/api/v1/videos/upload`, {
    multipart: {
      name,
      channelId: String(channelId),
      privacy: String(VIDEO_PRIVACY_PUBLIC),
      videofile: { name: file, mimeType: "video/mp4", buffer: fixture(file) },
    },
  });
  expect(uploaded.status(), `the upload answered ${await uploaded.text()}`).toBe(200);
  return (await uploaded.json()).video;
}

module.exports = {
  PEERTUBE_ROLE_ADMINISTRATOR,
  PEERTUBE_ROLE_USER,
  TRANSCODE_ONCE_MS,
  VIDEO_PRIVACY_PUBLIC,
  VIDEO_STATE_PUBLISHED,
  fixture,
  gotoWithinRateLimit,
  openOutsideRateLimit,
  outsideRateLimit,
  passwordAccessToken,
  peertubeAccountOf,
  requestPasswordToken,
  signedInRequest,
  uploadFilm,
};
