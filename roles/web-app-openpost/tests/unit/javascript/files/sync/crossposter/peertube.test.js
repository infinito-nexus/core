"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { parseVideo, peertube, publishedPublic } = require("../../../../../../files/javascript/sync/crossposter/peertube");
const detail = require("./fixtures/peertube/video_detail.json");
const { data: videos } = require("./fixtures/peertube/videos.json");

const SOURCE = { base_url: "https://video.example", account: "press_channel", token: "a token of yesterday" };
const WITHHELD = [3, 4];

function server(known) {
  const request = async (url, options) => {
    assert.equal(options?.headers?.Authorization, undefined, "a token would expire");
    const { pathname, searchParams } = new URL(url);
    if (pathname.startsWith("/api/v1/videos/")) {
      const uuid = pathname.split("/").at(-1);
      const video = known.find((entry) => entry.uuid === uuid);
      if (WITHHELD.includes(video?.privacy.id)) {
        throw Object.assign(new Error("answered 403"), { status: 403 });
      }
      return { json: { ...video, ...detail, uuid } };
    }
    assert.equal(pathname, "/api/v1/video-channels/press_channel/videos");
    const start = Number(searchParams.get("start"));
    return { json: { data: known.slice(start, start + Number(searchParams.get("count"))) } };
  };
  return { request };
}

test("a video brings its title, the full description, its tags and the largest file", () => {
  const item = parseVideo(videos[0], detail);
  assert.deepEqual([item.title, item.text, item.tags], ["Conference talk", "Full description of the conference talk", ["talk", "fediverse"]]);
  assert.equal(item.cursor, videos[0].publishedAt);
  assert.deepEqual(item.media, [
    {
      url: "https://video.example/download/streaming-playlists/hls/videos/6a1c6b54-1080.mp4",
      mime: "video/mp4",
      description: "",
      size: 52_428_800,
    },
  ]);
});

test("a video without a file goes out as its text", () => {
  assert.deepEqual(parseVideo(videos[0], { files: [{ size: 1 }] }).media, []);
});

test("only a video that is published for everybody passes", () => {
  assert.deepEqual(videos.map(publishedPublic), [true, false, false]);
});

test("the newest video is where a route starts, and an empty channel starts at its first one", async () => {
  assert.equal(await peertube(SOURCE, server(videos)).newestCursor(), "2026-10-22T10:30:00.000Z");
  assert.equal(await peertube(SOURCE, server([])).newestCursor(), "");
});

test("only newer videos for everybody are forwarded", async () => {
  const source = peertube(SOURCE, server(videos));
  assert.deepEqual((await source.fetch("2026-10-22T09:00:00.000Z")).map(({ title }) => title), ["Conference talk"]);
  assert.deepEqual(await source.fetch("2026-10-22T10:30:00.000Z"), []);
});

test("a waiting video is read again as it is now", async () => {
  const known = structuredClone(videos);
  const source = peertube(SOURCE, server(known));
  const [item] = await source.fetch("2026-10-22T09:00:00.000Z");
  assert.deepEqual(await source.refresh(item), item);
  known[0].privacy.id = 2;
  assert.equal((await source.refresh(item)).visibility, "unlisted");
});

test("a waiting video its author has withdrawn fits no route, and a failing server still counts as one", async () => {
  const known = structuredClone(videos);
  const source = peertube(SOURCE, server(known));
  const [item] = await source.fetch("2026-10-22T09:00:00.000Z");
  for (const id of WITHHELD) {
    known[0].privacy.id = id;
    assert.deepEqual(await source.refresh(item), { ...item, visibility: "" });
  }
  const down = async () => Promise.reject(Object.assign(new Error("answered 502"), { status: 502 }));
  await assert.rejects(peertube(SOURCE, { request: down }).refresh(item), /answered 502/);
});

/** @returns {Promise<string[][]>} the titles each poll brings, from the oldest video of a channel on */
async function polls(channel) {
  const source = peertube(SOURCE, server(channel));
  const found = [];
  let items = await source.fetch("2026-11");
  while (items.length) {
    found.push(items.map(({ title }) => title));
    items = await source.fetch(items.at(-1).cursor);
  }
  return found;
}

const numbered = (length, publishedAt) =>
  Array.from({ length }, (_, index) => {
    const number = String(length - 1 - index).padStart(3, "0");
    return { ...videos[0], name: `video ${number}`, publishedAt: publishedAt(number) };
  });

test("a long backlog is read from its oldest video on, and none is lost", async () => {
  const backlog = numbered(250, (number) => `2026-11-${number}`);
  assert.deepEqual((await polls(backlog)).flat(), backlog.map(({ name }) => name).reverse());
});

test("videos published in the same moment go out in one poll, however many they are", async () => {
  const together = numbered(21, () => "2026-11-22T10:00:00.000Z");
  assert.deepEqual((await polls(together)).map((titles) => titles.length), [21]);
  const mixed = numbered(50, (number) => (Number(number) < 18 || Number(number) > 24 ? `2026-11-1${number}` : "2026-11-1018"));
  assert.deepEqual((await polls(mixed)).map((titles) => titles.length), [25, 20, 5]);
});
