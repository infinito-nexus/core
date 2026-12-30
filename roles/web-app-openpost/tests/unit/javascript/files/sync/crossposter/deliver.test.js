"use strict";

const assert = require("node:assert/strict");
const { existsSync } = require("node:fs");
const { basename } = require("node:path");
const test = require("node:test");

const { route } = require("./_posts");
const { ACCOUNTS, PublicError, RefusedError, World, answered } = require("./_world");

const PICTURE = { id: "7", type: "image", url: "https://microblog.example/media/7.png", description: "A red square" };
const INSTAGRAM = [{ id: "acc-ig", slug: "instagram-press", platform: "instagram" }];

async function queued({ routes = [route({ targets: { accounts: ["x-press"] } })], post = {}, accounts = ACCOUNTS } = {}) {
  const world = new World(routes).started().post(101, post);
  world.desk.accounts = [...accounts];
  await world.run();
  return world;
}

const toInstagram = () => queued({ routes: [route({ targets: { accounts: ["instagram-press"] } })], post: { media_attachments: [PICTURE] }, accounts: INSTAGRAM });

const failing = (error, matches) => (call) => (matches(call) ? error : null);
const creating = ({ method, path }) => method === "POST" && path.endsWith("/publications");
const publishing = ({ path }) => path.endsWith("/publish-now");

test("a route in review leaves a draft and publishes nothing", async () => {
  const world = await queued({ routes: [route({ mode: "review" })] });
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["drafted", "drafted"], []]);
  assert.equal(world.desk.publications.size, 2);
});

test("a route in auto publishes, and the text for X carries no link", async () => {
  const world = await queued({ routes: [route()] });
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["submitted", "submitted"], ["pub-1", "pub-2"]]);
  const texts = [...world.desk.publications.values()].map(({ source_text }) => source_text);
  assert.deepEqual(texts, ["Post 101", "Post 101\n\nhttps://microblog.example/@press/101"]);
  const { metadata, workspace_id } = world.desk.publications.get("pub-1");
  assert.deepEqual([metadata, workspace_id], [{ crossposter_route: "press", crossposter_source: "https://microblog.example/@press/101" }, "workspace-1"]);
});

test("a failure that may pass is tried again after a growing pause, until the tries are spent", async () => {
  const world = await queued();
  world.failing = failing(answered(503), creating);
  await world.run();
  const [row] = world.database.items;
  assert.deepEqual([row.state, row.attempts, row.last_error, row.next_attempt_at - world.now], ["pending", 1, "answered 503", 30_000]);
  assert.equal((await world.run())["post 1"], "waiting");
  world.minutes += 1;
  await world.run();
  assert.deepEqual([row.attempts, row.next_attempt_at - world.now], [2, 60_000]);
  world.minutes += 1;
  await world.run();
  assert.deepEqual([row.state, row.attempts], ["dead_lettered", 3]);
  assert.equal(world.desk.publications.size, 0);
});

test("the pause a server asks for is kept", async () => {
  const world = await queued();
  world.failing = failing(answered(429, { headers: { "retry-after": "900" } }), creating);
  await world.run();
  assert.equal(world.database.items[0].next_attempt_at - world.now, 900_000);
});

test("a try after the publication exists goes on with that publication", async () => {
  const world = await queued();
  world.failing = failing(answered(502), publishing);
  await world.run();
  assert.deepEqual([world.states(), world.database.items[0].publication_id], [["pending"], "pub-1"]);
  world.failing = () => null;
  world.minutes += 1;
  await world.run();
  assert.deepEqual([world.states(), world.desk.keys.length, world.desk.published()], [["submitted"], 1, ["pub-1"]]);
});

test("a run that ends before it could write anything down publishes nothing twice", async () => {
  const world = await queued();
  const { update } = world.database;
  world.database.update = () => {
    throw new Error("the connection is gone");
  };
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["pending"], ["pub-1"]]);
  world.database.update = update;
  await world.run();
  assert.deepEqual([world.states(), world.desk.keys.length, world.desk.publications.size], [["submitted"], 1, 1]);
  assert.equal(world.calls.filter(({ url }) => url.endsWith("/publish-now")).length, 1);
});

test("the media come from the post as it is now, with the token of the source", async () => {
  const world = await queued({ post: { media_attachments: [PICTURE] } });
  world.source.known.at(-1).media_attachments = [{ ...PICTURE, url: "https://microblog.example/media/7-optimised.png" }];
  await world.run();
  const [{ url, headers, trusted }] = world.downloads;
  assert.deepEqual([url, headers, trusted], ["https://microblog.example/media/7-optimised.png", { Authorization: "Bearer source-token" }, ["https://microblog.example"]]);
  const [{ media_id, alt_text }] = world.desk.publications.get("pub-1").media;
  assert.deepEqual([media_id, alt_text], ["media-1", "A red square"]);
  assert.equal(world.desk.validated, 1);
});

test("media on another origin never see the token of the source", async () => {
  const world = await queued({ post: { media_attachments: [{ ...PICTURE, url: "https://store.example/bucket/7.png" }] } });
  await world.run();
  assert.deepEqual(world.downloads.map(({ url, headers }) => [url, headers]), [["https://store.example/bucket/7.png", {}]]);
});

test("a file lies under its number and never under its remote name, and is gone after the run", async () => {
  const world = await queued({ post: { media_attachments: [{ ...PICTURE, url: "https://microblog.example/..%2F..%2Fetc%2Fpasswd.png" }] } });
  await world.run();
  const [{ target }] = world.downloads;
  assert.deepEqual([basename(target), existsSync(target)], ["media-0.png", false]);
  assert.equal(world.desk.media[0].filename, "media-0.png");
});

test("media the source has not ready yet are asked for again", async () => {
  const world = await queued({ post: { media_attachments: [PICTURE] } });
  world.download = () => {
    throw answered(404);
  };
  await world.run();
  const [row] = world.database.items;
  assert.deepEqual([row.state, row.last_error], ["pending", "the source media is not available yet: answered 404"]);
});

test("media at an address nobody may load end the post at once", async () => {
  const world = await queued({ post: { media_attachments: [{ ...PICTURE, url: "file:///etc/passwd" }] } });
  world.download = () => {
    throw new RefusedError("file:///etc/passwd is no address of a web server");
  };
  await world.run();
  assert.deepEqual([world.states(), world.database.items[0].attempts, world.desk.media], [["dead_lettered"], 1, []]);
});

test("a picture for Instagram becomes a JPEG", async () => {
  const world = await toInstagram();
  await world.run();
  assert.deepEqual([world.states(), world.uploads.map(({ content }) => content)], [["submitted"], ["jpeg of picture"]]);
  assert.deepEqual([world.desk.media[0].mime_type, world.desk.media[0].filename], ["image/jpeg", "media-0-converted.jpg"]);
});

test("a picture that is none, breaks or is too large ends the post at once", async () => {
  const world = await toInstagram();
  world.toJpeg = () => {
    throw Object.assign(new PublicError("The picture cannot be read"), { transient: false });
  };
  await world.run();
  assert.deepEqual([world.states(), world.database.items[0].last_error], [["dead_lettered"], "The picture cannot be read"]);
});

test("a refusal of OpenPost ends the post at once", async () => {
  const world = await queued();
  world.failing = failing(Object.assign(answered(422, { answer: '{"error":"too long"}' }), { transient: false }), creating);
  const { "post 1": outcome } = await world.run();
  assert.match(outcome, /@press\/101 to x: answered 422: \{"error":"too long"\}/);
  assert.deepEqual([world.states(), world.database.items[0].last_error], [["dead_lettered"], 'answered 422: {"error":"too long"}']);
});

test("a fault of the program itself is not counted as a try", async () => {
  const world = await queued();
  world.failing = failing(new TypeError("undefined is not a function"), creating);
  assert.equal((await world.run())["post 1"], "undefined is not a function");
  assert.deepEqual([world.states(), world.database.items[0].attempts], [["pending"], 0]);
});
