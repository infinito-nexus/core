"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { endingOf, typeOf } = require("../../../../../../files/javascript/sync/crossposter/types");

test("the ending of the address tells the type, whatever follows it", () => {
  assert.equal(typeOf({ url: "https://m.example/a.PNG?size=original#top", type: "video" }), "image/png");
  assert.equal(typeOf({ url: "https://m.example/a.jpeg", type: "image" }), "image/jpeg");
});

test("without a known ending the kind of the attachment tells it", () => {
  assert.equal(typeOf({ url: "https://m.example/media/17", type: "gifv" }), "video/mp4");
  assert.equal(typeOf({ url: "https://m.example/v1.2/file", type: "image" }), "image/jpeg");
  assert.equal(typeOf({ type: "unknown" }), "application/octet-stream");
});

test("a file gets the usual ending of its type", () => {
  assert.deepEqual(["image/jpeg", "video/mp4", "audio/mpeg", "application/octet-stream"].map(endingOf), [".jpg", ".mp4", ".mp3", ""]);
});
