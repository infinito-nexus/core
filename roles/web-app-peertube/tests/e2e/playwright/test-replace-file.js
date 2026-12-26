const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { test, expect } = require("@playwright/test");

const { PEERTUBE_ROLE_USER, outsideRateLimit, passwordAccessToken } = require("./peertube-api");
const { resolveTimeout } = require("./timeouts");

const VIDEO_STATE_PUBLISHED = 1;
const VIDEO_PRIVACY_PUBLIC = 1;
const FIRST = { name: "short.mp4", seconds: 5, height: 720 };
const SECOND = { name: "shorter.mp4", seconds: 2, height: 240 };
const SWITCH = { true: true, false: false };
const BYTES_ABOVE_GENERAL_PROXY_LIMIT = 7 * 1024 * 1024;
const REQUEST_MS = 60_000;
const TRANSCODE_ONCE_MS = 180_000;
const TRANSCODE_BOTH_FILES_MS = 600_000;

const fixture = (name) => fs.readFileSync(path.join(__dirname, "fixtures", "video", name));

function largeFixture(name) {
  const free = Buffer.alloc(BYTES_ABOVE_GENERAL_PROXY_LIMIT);
  free.writeUInt32BE(free.length, 0);
  free.write("free", 4, "latin1");
  return Buffer.concat([fixture(name), free]);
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

async function createAccount(request, base, rootToken, username, domain) {
  const password = crypto.randomBytes(24).toString("hex");
  const created = await signedInRequest(request, rootToken, "POST", `${base}/api/v1/users`, {
    data: { username, password, email: `${username}@${domain}`, role: PEERTUBE_ROLE_USER },
  });
  expect(created.status(), `creating ${username} answered ${await created.text()}`).toBe(200);
  return password;
}

async function uploadVideo(request, base, token) {
  const me = await signedInRequest(request, token, "GET", `${base}/api/v1/users/me`, {});
  expect(me.status()).toBe(200);
  const uploaded = await signedInRequest(request, token, "POST", `${base}/api/v1/videos/upload`, {
    multipart: {
      name: "infinito replace check",
      channelId: String((await me.json()).videoChannels[0].id),
      privacy: String(VIDEO_PRIVACY_PUBLIC),
      videofile: { name: FIRST.name, mimeType: "video/mp4", buffer: fixture(FIRST.name) },
    },
  });
  expect(uploaded.status(), `the upload answered ${await uploaded.text()}`).toBe(200);
  return (await uploaded.json()).video;
}

async function publishedVideo(request, base, token, uuid, film) {
  let video;
  await expect
    .poll(
      async () => {
        const response = await signedInRequest(request, token, "GET", `${base}/api/v1/videos/${uuid}`, {});
        if (!response.ok()) return { status: response.status() };
        video = await response.json();
        const played = video.streamingPlaylists.flatMap(({ files }) => files.map(({ resolution }) => resolution.id));
        return { state: video.state.id, seconds: video.duration, height: Math.max(...played) };
      },
      { timeout: resolveTimeout(TRANSCODE_ONCE_MS), message: `video ${uuid} must be published and play ${film.name}` },
    )
    .toEqual({ state: VIDEO_STATE_PUBLISHED, seconds: film.seconds, height: film.height });
  return video;
}

function startReplacement(request, base, token, uuid, body) {
  return signedInRequest(request, token, "POST", `${base}/api/v1/videos/${uuid}/source/replace-resumable`, {
    headers: { "X-Upload-Content-Length": String(body.length), "X-Upload-Content-Type": "video/mp4" },
    data: { filename: SECOND.name },
  });
}

async function replaceFile(request, base, token, uuid, body) {
  const started = await startReplacement(request, base, token, uuid, body);
  expect(started.status(), `the replacement answered ${await started.text()}`).toBe(201);
  const replaced = await signedInRequest(request, token, "PUT", new URL(started.headers().location, base).href, {
    headers: {
      "Content-Type": "application/octet-stream",
      "Content-Range": `bytes 0-${body.length - 1}/${body.length}`,
    },
    data: body,
  });
  expect(replaced.status(), `the new file answered ${await replaced.text()}`).toBe(200);
}

async function expectRefusal(response, reason) {
  expect(response.status()).toBe(403);
  expect((await response.json()).detail).toBe(reason);
}

async function removeAccount(request, base, rootToken, username) {
  const listed = await signedInRequest(request, rootToken, "GET", `${base}/api/v1/users?search=${username}`, {});
  if (!listed.ok()) throw new Error(`the account list answered ${listed.status()}`);
  for (const { id } of (await listed.json()).data.filter((account) => account.username === username)) {
    const removed = await signedInRequest(request, rootToken, "DELETE", `${base}/api/v1/users/${id}`, {});
    if (!removed.ok()) throw new Error(`the removal answered ${removed.status()}`);
  }
}

exports.register = function (env) {
  test("owner: replaces a video file behind the same address only while the inventory allows it", async ({ request }) => {
    test.setTimeout(resolveTimeout(TRANSCODE_BOTH_FILES_MS));
    const allowed = SWITCH[process.env.VIDEO_FILE_UPDATE];
    expect(allowed, "VIDEO_FILE_UPDATE must be true or false").toBeDefined();
    const base = env.peertubeBaseUrl.replace(/\/$/, "");
    const rootToken = await passwordAccessToken(request, base, env.rootUsername, env.rootPassword);
    const accounts = [];
    const signedIn = async (name) => {
      const username = `${name}${Date.now()}`;
      accounts.push(username);
      const password = await createAccount(request, base, rootToken, username, env.canonicalDomain);
      return passwordAccessToken(request, base, username, password);
    };

    try {
      const owner = await signedIn("owner");
      const { uuid } = await uploadVideo(request, base, owner);
      const before = await publishedVideo(request, base, owner, uuid, FIRST);
      const body = largeFixture(SECOND.name);

      if (!allowed) {
        await expectRefusal(
          await startReplacement(request, base, owner, uuid, body),
          "Updating the file of an existing video is not allowed on this instance",
        );
        await publishedVideo(request, base, owner, uuid, FIRST);
        return;
      }

      const stranger = await signedIn("stranger");
      await expectRefusal(
        await startReplacement(request, base, stranger, uuid, body),
        "Cannot manage a video of another user.",
      );

      await replaceFile(request, base, owner, uuid, body);
      const after = await publishedVideo(request, base, owner, uuid, SECOND);
      expect([after.id, after.uuid, after.shortUUID, after.url]).toEqual([
        before.id,
        before.uuid,
        before.shortUUID,
        before.url,
      ]);
    } finally {
      for (const username of accounts) {
        await removeAccount(request, base, rootToken, username).catch((error) =>
          console.warn(`teardown of ${username} failed: ${error.message}`),
        );
      }
    }
  });
};
