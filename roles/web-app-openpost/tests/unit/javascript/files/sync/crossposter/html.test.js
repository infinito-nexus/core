"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { htmlToText } = require("../../../../../../files/javascript/sync/crossposter/html");

test("the HTML of Mastodon becomes a text with whole links and mentions", () => {
  const html = [
    '<p>Hello <span class="h-card"><a href="https://social.example/@alice" class="u-url mention">@<span>alice</span></a></span> see ',
    '<a href="https://example.org/page?a=1&amp;b=2" rel="nofollow"><span class="invisible">https://</span><span class="">example.org/page</span></a></p>',
    '<p>second<br>line <a href="https://social.example/tags/news" class="mention hashtag">#<span>news</span></a></p>',
  ].join("");
  assert.equal(htmlToText(html), "Hello @alice@social.example see https://example.org/page?a=1&b=2\n\nsecond\nline #news");
});

test("a mention that names its server already gets no second one, and a link without an address keeps its text", () => {
  assert.equal(htmlToText('<a class="mention" href="https://a.example/@b">@b@c.example</a> <a>plain</a>'), "@b@c.example plain");
});

test("references become characters once, and an unknown one stays", () => {
  assert.equal(htmlToText("a &lt;b&gt; &amp;amp; &#039;&#x1F600; &quot;&hearts;&#99999999;"), "a <b> &amp; '\u{1F600} \"&hearts;&#99999999;");
  assert.equal(htmlToText("&#0;&#x110000;"), "&#0;&#x110000;");
});

test("a sign that only looks like the start of a tag stays, a comment goes", () => {
  assert.equal(htmlToText("1 < 2 <!-- <p>hidden</p> --><a href='x>y'>z</a>"), "1 < 2 x>y");
});

test("a long text full of open tags is read at once", () => {
  const started = process.hrtime.bigint();
  htmlToText('<a href="'.repeat(2000));
  assert.ok(process.hrtime.bigint() - started < 2_000_000_000n);
});
