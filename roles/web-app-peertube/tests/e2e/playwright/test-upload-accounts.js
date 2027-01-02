const https = require("node:https");
const { test, expect } = require("@playwright/test");

const {
  PEERTUBE_ROLE_USER,
  TRANSCODE_ONCE_MS,
  VIDEO_PRIVACY_PUBLIC,
  VIDEO_STATE_PUBLISHED,
  outsideRateLimit,
  passwordAccessToken,
  peertubeAccountOf,
  requestPasswordToken,
  signedInRequest,
  uploadFilm,
} = require("./peertube/api");
const { performKeycloakLoginForm } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { isOnionTarget, resolveTimeout } = require("./timeouts");

const FILM = "shorter.mp4";
const KEYCLOAK_REFUSAL = "#input-error-username, #input-error, .pf-v5-c-helper-text__item.pf-m-error";
const HALF_UPLOAD = Buffer.alloc(1024 * 1024);
const HALF_UPLOAD_ANSWER_MS = 20_000;

/**
 * Args:
 *   url: address of an upload.
 *
 * Returns:
 *   The answer to a request that sends only the first half of its body.
 */
function answerToHalfUpload(url) {
  return new Promise((resolve, reject) => {
    const upload = https.request(url, {
      method: "POST",
      agent: false,
      headers: { "Content-Type": "multipart/form-data; boundary=half", "Content-Length": 2 * HALF_UPLOAD.length },
      timeout: resolveTimeout(HALF_UPLOAD_ANSWER_MS),
    });
    upload.on("response", (response) => {
      resolve({ status: () => response.statusCode, headers: () => response.headers });
      upload.destroy();
    });
    upload.on("timeout", () =>
      upload.destroy(new Error(`${url} did not answer half an upload: the proxy waits for all of it`)),
    );
    upload.on("error", reject);
    upload.write(HALF_UPLOAD);
  });
}

function listedAccount() {
  const accounts = JSON.parse(Buffer.from(process.env.UPLOAD_ACCOUNTS_B64, "base64").toString("utf8"));
  expect(accounts.length, "every variant must list an upload account").toBeGreaterThan(0);
  return accounts[0];
}

async function expectUploadInto(request, base, token, channel) {
  const { uuid } = await uploadFilm(request, base, token, {
    channelId: channel.id,
    name: "infinito upload account check",
    file: FILM,
  });
  const address = `${base}/api/v1/videos/${uuid}`;
  try {
    await expect
      .poll(
        async () => {
          const response = await signedInRequest(request, token, "GET", address, {});
          if (!response.ok()) return { status: response.status() };
          const video = await response.json();
          return { channel: video.channel.name, state: video.state.id };
        },
        { timeout: resolveTimeout(TRANSCODE_ONCE_MS), message: `video ${uuid} must be published in ${channel.name}` },
      )
      .toEqual({ channel: channel.name, state: VIDEO_STATE_PUBLISHED });
  } finally {
    await signedInRequest(request, token, "DELETE", address, {})
      .then((removed) => {
        if (!removed.ok()) throw new Error(`PeerTube answered ${removed.status()}`);
      })
      .catch((error) => console.warn(`the removal of video ${uuid} failed: ${error.message}`));
  }
}

exports.register = function (shared) {
  const base = shared.env.peertubeBaseUrl.replace(/\/$/, "");

  test("guest: PeerTube refuses an upload before all of it has arrived", async () => {
    test.skip(isOnionTarget(), "Node.js opens no connection through the SOCKS proxy of Tor");
    const refused = await outsideRateLimit(() => answerToHalfUpload(`${base}/api/v1/videos/upload`));
    expect(refused.status()).toBe(401);
  });

  test("upload account: signs in by name and password and only uploads, up to its limit", async ({ request }) => {
    test.setTimeout(resolveTimeout(2 * TRANSCODE_ONCE_MS));
    const account = listedAccount();
    const token = await passwordAccessToken(request, base, account.username, account.password);

    const me = await (await signedInRequest(request, token, "GET", `${base}/api/v1/users/me`, {})).json();
    expect({ role: me.role.id, quota: me.videoQuota }).toEqual({ role: PEERTUBE_ROLE_USER, quota: account.quota });
    const channel = me.videoChannels.find(({ name }) => name === account.channel);
    expect(channel, `${account.username} must own the channel ${account.channel}`).toBeDefined();

    const administration = await signedInRequest(request, token, "GET", `${base}/api/v1/users`, {});
    expect(administration.status(), "the administration must stay closed").toBe(403);

    const beyond = await signedInRequest(request, token, "POST", `${base}/api/v1/videos/upload-resumable`, {
      headers: { "X-Upload-Content-Length": String(account.quota + 1), "X-Upload-Content-Type": "video/mp4" },
      data: { filename: FILM, name: "beyond the limit", channelId: channel.id, privacy: VIDEO_PRIVACY_PUBLIC },
    });
    expect(beyond.status(), "an upload beyond the storage limit must be refused").toBe(413);
    expect((await beyond.json()).code).toBe("quota_reached");

    await expectUploadInto(request, base, token, channel);
  });

  test("upload account: Keycloak refuses it, and an OIDC account still has no password sign-in", async ({
    page,
    request,
  }) => {
    skipUnlessServiceEnabled("sso");
    const account = listedAccount();
    await shared.openKeycloakLogin(page, account.key);
    await performKeycloakLoginForm(page, account.username, account.password, { settle: false });
    await expect(
      page.locator(KEYCLOAK_REFUSAL).first(),
      `Keycloak and its directory must not know ${account.username}`,
    ).toBeVisible({ timeout: resolveTimeout(30_000) });

    const { biberPassword, biberUsername, rootPassword, rootUsername } = shared.env;
    const rootToken = await passwordAccessToken(request, base, rootUsername, rootPassword);
    const member = await peertubeAccountOf(request, base, rootToken, biberUsername);
    expect(member.pluginAuth, `${biberUsername} must stay bound to the OIDC plugin`).toBeTruthy();
    const refused = await requestPasswordToken(request, base, biberUsername, biberPassword);
    expect(refused.status(), `${biberUsername} must not sign in past Keycloak`).toBe(400);
  });
};
