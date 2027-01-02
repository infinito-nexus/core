const crypto = require("node:crypto");
const { test, expect } = require("@playwright/test");

const {
  TRANSCODE_ONCE_MS,
  VIDEO_STATE_PUBLISHED,
  fixture,
  passwordAccessToken,
  signedInRequest,
  uploadFilm,
} = require("./peertube/api");
const { recordVideoOptions } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const AUDIO_TRACK_STATE_PUBLISHED = 1;
const VIDEO_BEING_TRANSCODED = 409;
const SOURCE = "short.mp4";
const TRACKS = [
  { language: "de", label: "Deutsch", source: "tones/440hz.mp4" },
  { language: "fr", label: "Français", source: "tones/880hz.mp4" },
];
const ANSWER = { fork: 401, upstream: 400 };
const PREFERRED_LANGUAGE = "peertube-videojs-preferred-audio-language";
const AUDIO_RENDITION = /^#EXT-X-MEDIA:TYPE=AUDIO,.*NAME="([^"]*)",LANGUAGE="[^"]*".*URI="([^"]*)"/;
const PLAYED_SECONDS = 1;

const recordedTest = test.extend({
  page: async ({ browser }, use, testInfo) => {
    const context = await browser.newContext(recordVideoOptions(testInfo));
    await use(await context.newPage());
    await context.close();
  },
});

function trackPath(base, video, language) {
  return `${base}/api/v1/videos/${video}/audio-tracks/${language}`;
}

async function publishedVideo(request, base, token, uuid) {
  await expect
    .poll(
      async () => {
        const response = await signedInRequest(request, token, "GET", `${base}/api/v1/videos/${uuid}`, {});
        if (!response.ok()) return { status: response.status() };
        const { state, streamingPlaylists } = await response.json();
        return { state: state.id, hlsVideo: streamingPlaylists.some(({ files }) => files.some(({ hasVideo }) => hasVideo)) };
      },
      {
        timeout: resolveTimeout(TRANSCODE_ONCE_MS),
        message: `video ${uuid} must be published with an HLS playlist that holds a video file before it takes an audio track`,
      },
    )
    .toEqual({ state: VIDEO_STATE_PUBLISHED, hlsVideo: true });
}

async function addTrack(request, base, token, uuid, track) {
  const { language, label, source } = track;
  let added;
  await expect
    .poll(
      async () => {
        added = await signedInRequest(request, token, "PUT", trackPath(base, uuid, language), {
          multipart: { label, audiofile: { name: `${language}.mp4`, mimeType: "video/mp4", buffer: fixture(source) } },
        });
        return added.status();
      },
      {
        intervals: [2_000, 5_000],
        timeout: resolveTimeout(TRANSCODE_ONCE_MS),
        message: `video ${uuid} must finish transcoding before it takes an audio track`,
      },
    )
    .not.toBe(VIDEO_BEING_TRANSCODED);
  expect(added.status(), `adding the ${language} track answered ${await added.text()}`).toBe(204);
}

async function listedTracks(request, base, token, uuid) {
  const listed = await signedInRequest(request, token, "GET", `${base}/api/v1/videos/${uuid}/audio-tracks`, {});
  if (!listed.ok()) return { status: listed.status() };
  return (await listed.json()).data.map(({ language, state }) => ({ language: language.id, state: state.id }));
}

async function audioRenditions(request, base, uuid) {
  const video = await request.get(`${base}/api/v1/videos/${uuid}`, { timeout: resolveTimeout(30_000) });
  expect(video.status()).toBe(200);
  const master = await request.get((await video.json()).streamingPlaylists[0].playlistUrl, { timeout: resolveTimeout(30_000) });
  expect(master.status()).toBe(200);
  const entries = (await master.text()).split("\n").map((line) => line.match(AUDIO_RENDITION)).filter(Boolean);
  return Object.fromEntries(entries.map(([, name, uri]) => [name, uri]));
}

function playlistRequest(page, uri) {
  return page.waitForRequest((sent) => new URL(sent.url()).pathname.endsWith(`/${uri}`));
}

function currentTime(page) {
  return page.locator("video").evaluate((video) => video.currentTime);
}

async function playAndPause(page) {
  await page.locator("video").evaluate((video) => {
    video.muted = true;
  });
  await page.locator(".vjs-big-play-button").click();
  await expect.poll(() => currentTime(page)).toBeGreaterThan(PLAYED_SECONDS);
  await page.locator("video").evaluate((video) => video.pause());
}

async function openPlayer(page, base, uuid) {
  await page.goto(`${base}/videos/embed/${uuid}?title=0&warningTitle=0&peertubeLink=0&p2p=0`);
  await playAndPause(page);
}

function audioEntry(page) {
  return page.locator(".vjs-main-menu .vjs-menu-item").filter({ has: page.getByText("Audio Track", { exact: true }) });
}

async function withSettings(page, read) {
  await page.locator(".video-js").hover();
  await page.locator(".vjs-settings").click();
  await expect(page.locator(".vjs-settings-dialog")).toBeVisible();
  const result = await read();
  await page.keyboard.press("Escape");
  await expect(page.locator(".vjs-settings-dialog")).toBeHidden();
  return result;
}

function selectedAudio(page) {
  return withSettings(page, () => audioEntry(page).locator(".vjs-settings-sub-menu-value").textContent());
}

async function switchAudio(page, label, uri) {
  const before = await currentTime(page);
  const loaded = playlistRequest(page, uri);
  await withSettings(page, async () => {
    await audioEntry(page).click();
    await page.locator(".vjs-settings-sub-menu.vjs-audio-track-button .vjs-menu-item").filter({ hasText: label }).click();
  });
  await loaded;
  expect(await currentTime(page), `switching to ${label} must keep the position`).toBeCloseTo(before, 1);
  expect(await selectedAudio(page)).toBe(label);
}

async function removeTracks(request, base, token, uuid) {
  for (const { language } of TRACKS) {
    const removed = await signedInRequest(request, token, "DELETE", trackPath(base, uuid, language), {});
    expect(removed.status(), `deleting the ${language} track answered ${await removed.text()}`).toBe(204);
  }
  await expect
    .poll(() => audioRenditions(request, base, uuid), {
      timeout: resolveTimeout(60_000),
      message: `the master playlist of ${uuid} must drop the deleted tracks`,
    })
    .toEqual({});
}

function register({ peertubeBaseUrl, rootUsername, rootPassword, fork }) {
  const image = fork ? "fork" : "upstream";

  test(`audio tracks: the ${image} image answers an anonymous upload of a track with ${ANSWER[image]}`, async ({ request }) => {
    const response = await request.fetch(trackPath(peertubeBaseUrl, crypto.randomUUID(), TRACKS[0].language), {
      method: "PUT",
      timeout: resolveTimeout(30_000),
    });
    expect(
      response.status(),
      fork
        ? "the fork must reach PeerTube through the proxy and refuse the anonymous upload"
        : "upstream PeerTube now knows audio tracks: compare its release with the fork and drop the fork once it is covered",
    ).toBe(ANSWER[image]);
  });

  recordedTest("audio tracks: the fork player switches between two languages and remembers the choice", async ({ page, request }) => {
    test.skip(!fork, "only the fork image stores audio tracks");
    test.setTimeout(resolveTimeout(4 * TRANSCODE_ONCE_MS));

    const token = await passwordAccessToken(request, peertubeBaseUrl, rootUsername, rootPassword);
    const me = await signedInRequest(request, token, "GET", `${peertubeBaseUrl}/api/v1/users/me`, {});
    expect(me.status()).toBe(200);
    const channelId = (await me.json()).videoChannels[0].id;
    const video = await uploadFilm(request, peertubeBaseUrl, token, { channelId, name: "infinito audio track check", file: SOURCE });
    await publishedVideo(request, peertubeBaseUrl, token, video.uuid);

    for (const track of TRACKS) await addTrack(request, peertubeBaseUrl, token, video.uuid, track);
    await expect
      .poll(() => listedTracks(request, peertubeBaseUrl, token, video.uuid), {
        timeout: resolveTimeout(TRANSCODE_ONCE_MS),
        message: `both tracks of ${video.uuid} must be published`,
      })
      .toEqual(TRACKS.map(({ language }) => ({ language, state: AUDIO_TRACK_STATE_PUBLISHED })));
    const uris = await audioRenditions(request, peertubeBaseUrl, video.uuid);
    expect(Object.keys(uris).sort()).toEqual(TRACKS.map(({ label }) => label).sort());

    await openPlayer(page, peertubeBaseUrl, video.uuid);
    for (const { label } of [...TRACKS].reverse()) await switchAudio(page, label, uris[label]);

    const [remembered] = TRACKS;
    const reloaded = playlistRequest(page, uris[remembered.label]);
    await page.reload();
    await playAndPause(page);
    await reloaded;
    expect(await page.evaluate((key) => localStorage.getItem(key), PREFERRED_LANGUAGE)).toBe(remembered.language);
    expect(await selectedAudio(page)).toBe(remembered.label);

    await removeTracks(request, peertubeBaseUrl, token, video.uuid);
    await openPlayer(page, peertubeBaseUrl, video.uuid);
    await withSettings(page, () => expect(audioEntry(page)).toBeHidden());

    const removed = await signedInRequest(request, token, "DELETE", `${peertubeBaseUrl}/api/v1/videos/${video.uuid}`, {});
    expect(removed.status()).toBe(204);
  });
}

module.exports = { register };
