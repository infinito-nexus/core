"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { compose, count, mentions, prepare, rewriteMentions, shorten } = require("../../../../../../files/javascript/sync/crossposter/adapt");
const { post } = require("./_posts");

const URL = "https://example.org/a/very/long/path/that/would/count/far/more/than/twenty/three";
const PICTURE = { url: "https://microblog.example/a.png", mime: "image/png", description: "A red square", size: 2048 };
const SMALL_VIDEO = { url: "https://video.example/a.mp4", mime: "video/mp4", description: "", size: 10 * 1024 * 1024 };
const LARGE_VIDEO = { ...SMALL_VIDEO, url: "https://video.example/b.mp4", size: 200 * 1024 * 1024 };
const TEMPLATES = { default: "{text}\n\n{source_url}", x: "{text}" };
const LIMITS = { x: 280, threads: 500 };

const planned = (item, network, mode = "auto") => prepare(item, network, TEMPLATES[network] ?? TEMPLATES.default, mode);
const talk = (video) => post({ platform: "peertube", media: [video], title: "Talk", text: "About the talk", url: "https://video.example/w/abc" });

test("Mastodon counts a link as twenty-three characters and a remote mention by its name", () => {
  assert.equal(count(`see ${URL}`, "mastodon"), 4 + 23);
  assert.equal(count("@alice@social.example hi", "mastodon"), "@alice hi".length);
});

test("Mastodon counts what a person sees as one character as one", () => {
  assert.equal(count("\u{1F468}\u200D\u{1F469}\u200D\u{1F467}", "mastodon"), 1);
  assert.equal(count("e\u0301", "mastodon"), 1);
});

test("X counts Chinese characters, Japanese characters and emoji twice, and a link as twenty-three", () => {
  const counted = Object.entries({ abc: 3, 日本: 4, "\u{1F600}": 2, "\u{1F44D}\u{1F3FD}": 2, "“ok”": 4, [URL]: 23 });
  counted.forEach(([text, length]) => assert.equal(count(text, "x"), length, text));
});

test("a text up to the limit of its network stays whole, one character more does not", () => {
  for (const [network, limit] of Object.entries(LIMITS)) {
    assert.equal(shorten("a".repeat(limit), network), "a".repeat(limit));
    assert.equal(shorten("a".repeat(limit + 1), network), "…");
  }
});

test("a long text is cut between two words, and as late as possible", () => {
  const shortened = shorten(Array(100).fill("word").join(" "), "x");
  assert.equal(shortened, `${Array(55).fill("word").join(" ")}…`);
  assert.ok(count(shortened, "x") <= LIMITS.x);
});

test("a cut leaves links and hashtags whole", () => {
  const text = `${"lorem ".repeat(50)}${URL} #fediverse ${"ipsum ".repeat(50)}`;
  const shortened = shorten(text, "threads");
  assert.ok(shortened.includes(`${URL} #fediverse ipsum`));
  assert.ok(shortened.slice(0, -1).split(" ").every((token) => text.split(" ").includes(token)));
});

test("Instagram gets at most thirty hashtags", () => {
  const text = `caption ${Array.from({ length: 40 }, (_, index) => `#tag${index}`).join(" ")}`;
  assert.equal(shorten(text, "instagram").match(/#/g).length, 30);
});

test("a cut leaves the room that is asked for", () => {
  assert.ok(count(shorten("a ".repeat(400), "x", 30), "x") <= LIMITS.x - 30);
});

test("the handles of other servers are found", () => {
  assert.deepEqual(mentions("hi @alice@social.example and @bob@pix.example."), ["@alice@social.example", "@bob@pix.example"]);
});

test("a handle stays in the Fediverse, becomes a name for X and a link to the profile elsewhere", () => {
  const rewritten = { mastodon: "hi @alice@social.example", x: "hi alice", linkedin: "hi alice (https://social.example/@alice)" };
  Object.entries(rewritten).forEach(([network, text]) => assert.equal(rewriteMentions("hi @alice@social.example", network), text));
});

test("the template adds the address of the post, and the whole still fits its network", () => {
  const source = "https://social.example/@press/1";
  assert.equal(compose(TEMPLATES.default, "hello", source, "linkedin"), `hello\n\n${source}`);
  const composed = compose(TEMPLATES.default, "word ".repeat(200), source, "x");
  assert.ok(count(composed, "x") <= LIMITS.x);
  assert.ok(composed.endsWith(source));
});

test("a text with signs that mean something to a replacement goes out unchanged", () => {
  const text = "costs $& and $1 and {source_url}";
  assert.equal(compose("{text}", text, "https://social.example/@press/1", "linkedin"), text);
});

test("a template without room for the text still gives a text", () => {
  assert.equal(compose(`${"a".repeat(300)} {text}`, "", "", "x"), `${"a".repeat(300)} …`);
});

test("a post without media becomes a short text with its address", () => {
  const plan = planned(post(), "linkedin");
  assert.deepEqual([plan.profile, plan.draftOnly, plan.skip], ["short_text", false, ""]);
  assert.equal(plan.text, "Hello world\n\nhttps://microblog.example/@press/1");
  assert.equal(planned(post(), "x").text, "Hello world");
});

test("the title is that of the source, or the start of the first line", () => {
  assert.equal(planned(post({ text: `${"\u{1F600}".repeat(120)}\nmore` }), "linkedin").title, "\u{1F600}".repeat(100));
  assert.equal(planned(talk(SMALL_VIDEO), "youtube").title, "Talk");
});

test("review, a content warning and a handle nobody knows there keep the post a draft", () => {
  const thanks = post({ text: "thanks @alice@social.example" });
  assert.equal(planned(post(), "linkedin", "review").draftOnly, true);
  assert.equal(planned(post({ spoiler: "politics" }), "linkedin").draftOnly, true);
  assert.equal(planned(thanks, "linkedin").draftOnly, true);
  assert.equal(planned(thanks, "mastodon").draftOnly, false);
});

test("a picture keeps its description, and becomes a JPEG only where nothing else is taken", () => {
  const pictured = post({ media: [PICTURE] });
  const plan = planned(pictured, "facebook");
  assert.equal(plan.profile, "image_post");
  assert.deepEqual(plan.media, [{ ...PICTURE, jpeg: false }]);
  assert.equal(planned(pictured, "instagram").media[0].jpeg, true);
});

test("Pixelfed gets no post without media", () => {
  assert.equal(planned(post(), "pixelfed").skip, "pixelfed accepts only posts with media");
  assert.equal(planned(post({ media: [PICTURE] }), "pixelfed").skip, "");
});

test("a video too large for Mastodon goes there as a link, also when the template names none", () => {
  for (const template of Object.values(TEMPLATES)) {
    const plan = prepare(talk(LARGE_VIDEO), "mastodon", template, "auto");
    assert.deepEqual([plan.media, plan.profile], [[], "short_text"]);
    assert.equal(plan.text.split("https://video.example/w/abc").length, 2);
  }
});

test("a small video goes out as a file with title and text", () => {
  const plan = planned(talk(SMALL_VIDEO), "youtube");
  assert.equal(plan.profile, "video");
  assert.deepEqual(plan.media, [{ ...SMALL_VIDEO, jpeg: false }]);
  assert.ok(plan.text.startsWith("Talk\n\nAbout the talk"));
});
