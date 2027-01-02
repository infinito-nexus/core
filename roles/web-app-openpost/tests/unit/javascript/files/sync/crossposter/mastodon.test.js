"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { mastodon, parseStatus } = require("../../../../../../files/javascript/sync/crossposter/mastodon");
const { microblog } = require("./_microblog");
const statuses = require("./fixtures/mastodon/statuses.json");
const pixelfedStatuses = require("./fixtures/pixelfed_statuses.json");

const SOURCE = { platform: "mastodon", base_url: "https://microblog.example", account: "press", token: "token" };

test("a status becomes a post of the queue", () => {
  const item = parseStatus(statuses[0], "mastodon");
  assert.equal(item.uri, statuses[0].uri);
  assert.equal(item.text, "Launching our #fediverse presence");
  assert.deepEqual([item.visibility, item.tags, item.cursor, item.platform], ["public", ["fediverse"], statuses[0].id, "mastodon"]);
});

test("media keeps its type and its description", () => {
  const [medium] = parseStatus(statuses[1], "mastodon").media;
  assert.deepEqual([medium.mime, medium.description, medium.size], ["image/png", "A red square", 0]);
});

test("the application, the content warning and the answered post are kept for the filters", () => {
  assert.equal(parseStatus(statuses[2], "mastodon").application, "OpenPost");
  const answered = parseStatus(statuses[3], "mastodon");
  assert.deepEqual([answered.spoiler, answered.in_reply_to, answered.text], ["politics", "109000000000000001", "@alice@social.example agreed"]);
});

test("the newest status is where a route starts, and an empty account starts at zero", async () => {
  assert.equal(await mastodon(SOURCE, microblog(statuses)).newestCursor(), "109000000000000104");
  assert.equal(await mastodon(SOURCE, microblog([])).newestCursor(), "0");
});

test("newer statuses come oldest first, without replies and boosts", async () => {
  const server = microblog(statuses);
  const items = await mastodon(SOURCE, server).fetch("109000000000000101");
  assert.deepEqual(items.map(({ cursor }) => cursor), ["109000000000000102", "109000000000000103", "109000000000000104"]);
  const [lookup, listing] = server.calls;
  assert.deepEqual([lookup.query, lookup.headers], [{ acct: "press" }, { Authorization: "Bearer token" }]);
  assert.deepEqual([listing.query.exclude_replies, listing.query.exclude_reblogs], ["true", "true"]);
});

test("a full page leads to the next one, and one account is looked up once", async () => {
  const many = Array.from({ length: 45 }, (_, index) => ({ ...statuses[0], id: String(200 + index), uri: `https://m.example/${index}` }));
  const server = microblog(many);
  const items = await mastodon(SOURCE, server).fetch("0");
  assert.equal(items.length, 45);
  assert.deepEqual(server.calls.map(({ query }) => query.min_id), [undefined, "0", "239"]);
});

test("one run reads no more than five pages and goes on there with the next", async () => {
  const many = Array.from({ length: 230 }, (_, index) => ({ ...statuses[0], id: String(1000 + index) }));
  const source = mastodon(SOURCE, microblog(many));
  const first = await source.fetch("0");
  assert.equal(first.length, 200);
  assert.equal((await source.fetch(first.at(-1).cursor)).length, 30);
});

test("a post is read again with the media it has now", async () => {
  const [attachment] = statuses[1].media_attachments;
  const server = microblog([{ ...statuses[1], media_attachments: [{ ...attachment, url: "https://m.example/optimised.png" }] }]);
  const fresh = await mastodon(SOURCE, server).refresh(parseStatus(statuses[1], "mastodon"));
  assert.equal(server.calls[0].path, `/api/v1/statuses/${statuses[1].id}`);
  assert.deepEqual([fresh.media[0].url, fresh.cursor], ["https://m.example/optimised.png", statuses[1].id]);
});

test("Pixelfed is asked without the filter it does not know, and the route sorts the boosts out", async () => {
  const pixelfed = microblog(pixelfedStatuses);
  const [own, boosted] = await mastodon({ ...SOURCE, platform: "pixelfed", base_url: "https://picture.example" }, pixelfed).fetch("0");
  const { query } = pixelfed.calls[1];
  assert.deepEqual([query.exclude_replies, "exclude_reblogs" in query], ["true", false]);
  assert.deepEqual([own.platform, own.reblog, boosted.platform, boosted.reblog], ["pixelfed", false, "pixelfed", true]);
  assert.deepEqual([own.media[0].mime, own.media[0].description], ["image/jpeg", "Sunset over the harbour"]);
});
