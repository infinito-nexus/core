"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { parseVideo, peertube, publishedPublic } = require("../../../../../../files/javascript/sync/crossposter/peertube");
const detail = require("./fixtures/peertube/video_detail.json");
const { data: videos } = require("./fixtures/peertube/videos.json");

const SOURCE = { base_url: "https://video.example", account: "press_channel", token: "a token of yesterday" };

function server(known) {
  const request = async (url, options) => {
    assert.equal(options?.headers?.Authorization, undefined, "a token would expire");
    const { pathname, searchParams } = new URL(url);
    if (pathname.startsWith("/api/v1/videos/")) {
      return { json: { ...detail, uuid: pathname.split("/").at(-1) } };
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

test("a long backlog is read from its oldest video on, and none is lost", async () => {
  const backlog = Array.from({ length: 250 }, (_, index) => {
    const number = String(249 - index).padStart(3, "0");
    return { ...videos[0], name: `video ${number}`, publishedAt: `2026-11-${number}` };
  });
  const source = peertube(SOURCE, server(backlog));
  const seen = [];
  let items = await source.fetch("2026-11");
  while (items.length) {
    seen.push(...items.map(({ title }) => title));
    items = await source.fetch(items.at(-1).cursor);
  }
  assert.deepEqual(seen, backlog.map(({ name }) => name).reverse());
});
