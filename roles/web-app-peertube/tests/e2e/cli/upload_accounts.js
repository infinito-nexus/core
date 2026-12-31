const assert = require("node:assert/strict");
const { execFileSync, spawnSync } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const { mkdtempSync, openAsBlob, readFileSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");

/**
 * Walks a probe account through its whole life, on top of the accounts the inventory lists.
 *
 * Input on stdin, as JSON:
 *   program: the program tasks/07_upload_accounts.yml runs.
 *   settings: the payload the deploy hands to it.
 *   oauth_client: client_id and client_secret of the web interface.
 */
const { oauth_client: oauthClient, program, settings } = JSON.parse(readFileSync(0, "utf8"));

const LIMIT = 100 * 1024 * 1024;
const VIDEO_STATE_PUBLISHED = 1;
const VIDEO_PRIVACY_PUBLIC = 1;
const PUBLISH_ATTEMPTS = 150;
const PUBLISH_WAIT_MS = 2_000;
const FFMPEG_FILM = ["-v", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=426x240:rate=25", "-pix_fmt", "yuv420p"];
const FFPROBE_FRAMES = ["-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0"];

const stamp = Date.now();
const secrets = settings.accounts.map(({ password }) => password);

function secret() {
  secrets.push(randomBytes(16).toString("hex"));
  return secrets.at(-1);
}

function account(key) {
  const username = `${key}_${stamp}`;
  return {
    key,
    username,
    email: `${username}@probe.invalid`,
    password: secret(),
    channel: `${username}_films`,
    quota: LIMIT,
  };
}

function deploy(accounts) {
  const run = spawnSync(process.execPath, ["--input-type=commonjs", "-e", program], {
    input: JSON.stringify({ ...settings, accounts: [...settings.accounts, ...accounts] }),
    encoding: "utf8",
  });
  const printed = run.stdout + run.stderr;
  assert.equal(secrets.some((password) => printed.includes(password)), false, "the deploy printed a password");
  return JSON.parse(run.stdout);
}

const unchanged = { changed: [], problems: [] };
const changed = (...names) => ({ changed: names, problems: [] });

async function call(method, target, { token, ...options } = {}) {
  const authorization = token === undefined ? {} : { Authorization: `Bearer ${token}` };
  return fetch(`${settings.url}${target}`, {
    ...options,
    method,
    headers: { ...authorization, ...options.headers },
    signal: AbortSignal.timeout(settings.timeout_ms),
  });
}

async function asRoot(method, target, body) {
  const headers = { ...settings.headers, "Content-Type": "application/json" };
  const response = await call(method, `/api/v1/users${target}`, { headers, body: JSON.stringify(body) });
  assert.ok(response.ok, `${method} /api/v1/users answered ${response.status}`);
  return response.status === 204 ? undefined : response.json();
}

async function idOf(username) {
  const { data } = await asRoot("GET", `?search=${username}`);
  return data.find((user) => user.username === username)?.id;
}

async function sessionsOf(username) {
  return (await asRoot("GET", `/${await idOf(username)}/token-sessions`)).total;
}

async function signIn({ username, password }) {
  const form = { ...oauthClient, grant_type: "password", username, password };
  const response = await call("POST", "/api/v1/users/token", { body: new URLSearchParams(form) });
  return { status: response.status, token: (await response.json()).access_token };
}

async function uploadFilm(token, channelName) {
  const { videoChannels } = await (await call("GET", "/api/v1/users/me", { token })).json();
  const { id } = videoChannels.find(({ name }) => name === channelName);
  const folder = mkdtempSync(path.join(tmpdir(), "upload-"));
  try {
    const file = path.join(folder, "film.mp4");
    execFileSync("ffmpeg", [...FFMPEG_FILM, file]);
    const body = new FormData();
    body.set("name", "infinito upload account check");
    body.set("channelId", String(id));
    body.set("privacy", String(VIDEO_PRIVACY_PUBLIC));
    body.set("videofile", await openAsBlob(file, { type: "video/mp4" }), "film.mp4");
    const uploaded = await call("POST", "/api/v1/videos/upload", { token, body });
    assert.equal(uploaded.status, 200, "the film must reach the channel");
    return (await uploaded.json()).video.uuid;
  } finally {
    rmSync(folder, { recursive: true });
  }
}

async function publishedFile(uuid) {
  for (let attempt = 0; attempt < PUBLISH_ATTEMPTS; attempt += 1) {
    const response = await call("GET", `/api/v1/videos/${uuid}`);
    if (response.ok) {
      const { state, files, streamingPlaylists } = await response.json();
      const playable = [...files, ...streamingPlaylists.flatMap((playlist) => playlist.files)];
      const film = playable.find(({ hasVideo }) => hasVideo);
      if (state.id === VIDEO_STATE_PUBLISHED && film !== undefined) return film.id;
    }
    await sleep(PUBLISH_WAIT_MS);
  }
  throw new Error("the film was never published");
}

async function framesForVisitor(uuid) {
  const address = `${settings.url}/download/videos/generate/${uuid}?videoFileIds=${await publishedFile(uuid)}`;
  return Number(execFileSync("ffprobe", [...FFPROBE_FRAMES, address], { encoding: "utf8" }));
}

async function step(title, check) {
  await check();
  console.log(`[OK]   ${title}`);
}

async function main() {
  const probe = account("probe");
  const stranger = account("stranger");
  let film;
  try {
    await step("the accounts of the inventory are converged, so a further deploy reports nothing", () => {
      assert.deepEqual(deploy([]), unchanged);
    });
    await step("a new account is created, and a deploy without a change reports nothing and never signs in", async () => {
      assert.deepEqual(deploy([probe]), changed("probe created"));
      assert.deepEqual(deploy([probe]), unchanged);
      assert.equal(await sessionsOf(probe.username), 0);
    });
    await step("the account signs in and uploads a film that a visitor can play", async () => {
      const { status, token } = await signIn(probe);
      assert.equal(status, 200);
      film = await uploadFilm(token, probe.channel);
      assert.ok((await framesForVisitor(film)) > 0);
    });
    await step("a changed password and storage limit arrive", async () => {
      const before = { ...probe };
      Object.assign(probe, { password: secret(), quota: 2 * LIMIT });
      assert.deepEqual(deploy([probe]), changed("probe updated: password, videoQuota"));
      assert.equal((await signIn(before)).status, 400);
      assert.equal((await signIn(probe)).status, 200);
      assert.equal((await asRoot("GET", `/${await idOf(probe.username)}`)).videoQuota, 2 * LIMIT);
    });
    await step("an account of somebody else is named and stays as it was", async () => {
      await asRoot("POST", "", {
        username: stranger.username,
        email: stranger.email,
        password: stranger.password,
        role: settings.role,
        videoQuota: LIMIT,
        channelName: stranger.channel,
      });
      const wanted = { ...stranger, password: secret(), quota: 2 * LIMIT };
      assert.deepEqual(deploy([probe, wanted]), {
        changed: [],
        problems: [`stranger: the PeerTube account ${stranger.username} belongs to somebody else`],
      });
      assert.equal((await signIn(stranger)).status, 200);
      assert.equal((await asRoot("GET", `/${await idOf(stranger.username)}`)).videoQuota, LIMIT);
    });
    await step("the sign-in of an account that left is refused, and its film still plays", async () => {
      assert.deepEqual(deploy([]), changed(`${probe.username} blocked`));
      assert.equal((await signIn(probe)).status, 400);
      assert.ok((await framesForVisitor(film)) > 0);
    });
    await step("an account that returns signs in again", async () => {
      assert.deepEqual(deploy([probe]), changed("probe unblocked"));
      assert.equal((await signIn(probe)).status, 200);
    });
  } finally {
    for (const { username } of [probe, stranger]) {
      const id = await idOf(username);
      if (id !== undefined) await asRoot("DELETE", `/${id}`);
    }
  }
}

main().catch((error) => {
  console.log(`[FAIL] ${error.message}`);
  process.exitCode = 1;
});
