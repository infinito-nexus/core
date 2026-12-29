const crypto = require("node:crypto");
const { test, expect } = require("@playwright/test");

const {
  TRANSCODE_ONCE_MS,
  VIDEO_STATE_PUBLISHED,
  fixture,
  passwordAccessToken,
  signedInRequest,
  uploadFilm,
} = require("./peertube-api");
const { resolveTimeout } = require("./timeouts");

const AUDIO_TRACK_STATE_PUBLISHED = 1;
const VIDEO_BEING_TRANSCODED = 409;
const LANGUAGE = "de";
const SOURCE = "short.mp4";
const ANSWER = { fork: 401, upstream: 404 };

function trackPath(base, video, language) {
  return `${base}/api/v1/videos/${video}/audio-tracks/${language}`;
}

async function publishedVideo(request, base, token, uuid) {
  await expect
    .poll(
      async () => {
        const response = await signedInRequest(request, token, "GET", `${base}/api/v1/videos/${uuid}`, {});
        return response.ok() ? (await response.json()).state.id : response.status();
      },
      { timeout: resolveTimeout(TRANSCODE_ONCE_MS), message: `video ${uuid} must be published before it takes an audio track` },
    )
    .toBe(VIDEO_STATE_PUBLISHED);
}

async function addTrack(request, base, token, uuid) {
  let added;
  await expect
    .poll(
      async () => {
        added = await signedInRequest(request, token, "PUT", trackPath(base, uuid, LANGUAGE), {
          multipart: { label: "Deutsch", audiofile: { name: SOURCE, mimeType: "video/mp4", buffer: fixture(SOURCE) } },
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
  return added;
}

function register({ peertubeBaseUrl, rootUsername, rootPassword, fork }) {
  const image = fork ? "fork" : "upstream";

  test(`audio tracks: the ${image} image answers an anonymous upload of a track with ${ANSWER[image]}`, async ({ request }) => {
    const response = await request.fetch(trackPath(peertubeBaseUrl, crypto.randomUUID(), LANGUAGE), {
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

  test("audio tracks: the fork publishes an added audio track of a video", async ({ request }) => {
    test.skip(!fork, "only the fork image stores audio tracks");

    const token = await passwordAccessToken(request, peertubeBaseUrl, rootUsername, rootPassword);
    const me = await signedInRequest(request, token, "GET", `${peertubeBaseUrl}/api/v1/users/me`, {});
    expect(me.status()).toBe(200);
    const channelId = (await me.json()).videoChannels[0].id;
    const video = await uploadFilm(request, peertubeBaseUrl, token, { channelId, name: "infinito audio track check", file: SOURCE });
    await publishedVideo(request, peertubeBaseUrl, token, video.uuid);

    const added = await addTrack(request, peertubeBaseUrl, token, video.uuid);
    expect(added.status(), `adding the track answered ${await added.text()}`).toBe(204);

    await expect
      .poll(
        async () => {
          const listed = await signedInRequest(request, token, "GET", `${peertubeBaseUrl}/api/v1/videos/${video.uuid}/audio-tracks`, {});
          if (!listed.ok()) return { status: listed.status() };
          return (await listed.json()).data.map(({ language, state }) => ({ language: language.id, state: state.id }));
        },
        { timeout: resolveTimeout(TRANSCODE_ONCE_MS), message: `the ${LANGUAGE} track of ${video.uuid} must be published` },
      )
      .toEqual([{ language: LANGUAGE, state: AUDIO_TRACK_STATE_PUBLISHED }]);

    const removed = await signedInRequest(request, token, "DELETE", `${peertubeBaseUrl}/api/v1/videos/${video.uuid}`, {});
    expect(removed.status()).toBe(204);
  });
}

module.exports = { register };
