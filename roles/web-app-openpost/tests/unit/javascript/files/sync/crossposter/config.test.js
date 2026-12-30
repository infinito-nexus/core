"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { fault, identity, refusal, routesOf, template } = require("../../../../../../files/javascript/sync/crossposter/config");
const { post, route, settingsOf } = require("./_posts");

const OPT_OUT = "nocrosspost";
const { source, filters, targets, attribution } = route();
const faultOf = (changes, settings = {}) => fault(settingsOf([route(changes)], settings));
const filtered = (changes) => route({ filters: { ...filters, ...changes } });
const refused = (changes, chosen = route()) => refusal(chosen, post(changes), OPT_OUT);

test("a complete route is taken as it is", () => {
  assert.equal(faultOf({}), "");
});

test("a wrong route is refused with its name and the field", () => {
  const wrong = [
    [{ source: { ...source, platform: "myspace" } }, "source.platform"],
    [{ source: { ...source, token: "" } }, "source.token"],
    [{ source: { ...source, base_url: "http://microblog.example" } }, "source.base_url"],
    [{ source: { ...source, base_url: "" } }, "source.base_url"],
    [{ source: { ...source, account: "" } }, "source.account"],
    [{ filters: { ...filters, visibility: [] } }, "filters.visibility"],
    [{ filters: { ...filters, visibility: ["public", "friends"] } }, "filters.visibility"],
    [{ filters: { ...filters, media: "some" } }, "filters.media"],
    [{ targets: {} }, "targets"],
    [{ targets: { ...targets, social_set: "Commercial" } }, "targets"],
    [{ mode: "yolo" }, "mode"],
    [{ attribution: { x: "{text}" } }, "attribution.default"],
    [{ attribution: { ...attribution, x: "{source_url}" } }, "attribution.x"],
  ];
  wrong.forEach(([changes, field]) => assert.ok(faultOf(changes).startsWith(`route 'press': ${field}: `), field));
  assert.match(fault(settingsOf([route({ name: "" })])), /every route needs a name/);
});

test("no fault shows a token", () => {
  assert.doesNotMatch(faultOf({ mode: "yolo" }) + faultOf({ source: { ...source, platform: "x" } }), /source-token/);
});

test("PeerTube needs no token", () => {
  const settings = settingsOf([route({ source: { ...source, platform: "peertube", token: "" } })], { platform: "peertube" });
  assert.equal(fault(settings), "");
});

test("an onion source may go without a certificate, but only where the platform knows onion addresses", () => {
  const changes = { source: { ...source, base_url: `http://microblog.${"a".repeat(56)}.onion` } };
  assert.equal(faultOf(changes), "");
  assert.match(faultOf(changes, { tor_suffix: "" }), /source\.base_url/);
});

test("no two routes share a name, also when another sync carries one of them", () => {
  assert.match(faultOf({}, { route_names: ["press", "press"] }), /^route 'press': name: is used more than once$/);
});

test("a number as name finds the rows of its route, which hold text", () => {
  assert.deepEqual(routesOf(settingsOf([route({ name: 2026 })])).map(({ name }) => name), ["2026"]);
});

test("a route without a mode waits for a review", () => {
  assert.deepEqual(
    routesOf(settingsOf([route({ mode: undefined }), route({ mode: "" }), route()])).map(({ mode }) => mode),
    ["review", "review", "auto"],
  );
});

test("a route keeps its place in the queue, with or without a slash behind its address", () => {
  const [slashed] = routesOf(settingsOf([route({ source: { ...source, base_url: "https://microblog.example/" } })]));
  assert.equal(identity(slashed), "mastodon https://microblog.example press");
  assert.equal(identity(slashed), identity(route()));
});

test("a network without a template of its own gets the default one", () => {
  assert.deepEqual([template(route(), "linkedin"), template(route(), "x")], ["{text}\n\n{source_url}", "{text}"]);
});

test("a public post is taken", () => {
  assert.equal(refused({}), "");
});

test("the hashtag of the author keeps a post at home, as a tag and in the text", () => {
  assert.equal(refused({ tags: ["news", "NoCrossPost"] }), "opt-out");
  assert.equal(refused({ text: "Hi #NoCrossPost" }), "opt-out");
});

test("another visibility, a reply, a boost and a post of OpenPost itself are left out", () => {
  const left = { visibility: { visibility: "unlisted" }, reply: { in_reply_to: "1" }, reblog: { reblog: true }, loop: { application: "OpenPost" } };
  Object.entries(left).forEach(([reason, changes]) => assert.equal(refused(changes), reason));
  assert.equal(refused({ in_reply_to: "1", reblog: true }, filtered({ exclude_replies: false, exclude_reblogs: false })), "");
});

test("a route can ask for a hashtag, which counts in the text too", () => {
  const tagged = filtered({ tags: ["#press"] });
  assert.equal(refused({ tags: ["news"] }, tagged), "tags");
  assert.equal(refused({ tags: ["Press"] }, tagged), "");
  assert.equal(refused({ text: "Launch day #Press" }, tagged), "");
  assert.equal(refused({ text: "Press day" }, tagged), "tags");
  assert.equal(refused({ text: "Look back #2026" }, filtered({ tags: [2026] })), "", "YAML reads an unquoted year as a number");
});

test("a route can ask for media or refuse it", () => {
  const media = [{ url: "https://microblog.example/a.png", mime: "image/png", description: "", size: 1024 }];
  assert.deepEqual([refused({}, filtered({ media: "required" })), refused({ media }, filtered({ media: "required" }))], ["media", ""]);
  assert.deepEqual([refused({}, filtered({ media: "none" })), refused({ media }, filtered({ media: "none" }))], ["", "media"]);
});
