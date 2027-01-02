"use strict";

const FEDIVERSE = new Set(["mastodon", "pixelfed", "peertube"]);
const JPEG_ONLY = new Set(["instagram"]);
const NEEDS_MEDIA = new Set(["pixelfed"]);
const LIMITS = {
  mastodon: { characters: 500, counter: "mastodon" },
  pixelfed: { characters: 500 },
  peertube: { characters: 10000 },
  bluesky: { characters: 300 },
  x: { characters: 280, counter: "x" },
  threads: { characters: 500 },
  facebook: { characters: 63206 },
  instagram: { characters: 2200, hashtags: 30 },
  linkedin: { characters: 3000 },
  youtube: { characters: 5000 },
  tiktok: { characters: 2200 },
};
const URL_WEIGHT = 23;
const MASTODON_VIDEO_BYTES = 99 * 1024 * 1024;
const TITLE_CHARACTERS = 100;
const ELLIPSIS = "…";
const SOURCE_URL = "{source_url}";
const TEXT = "{text}";

const LINK = /https?:\/\/[^\s<>"']+/g;
const MENTION = /(?<![\p{L}\p{N}_@])@([A-Za-z0-9_][A-Za-z0-9_.-]*)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)/gu;
const HASHTAG = /(?<![\p{L}\p{N}_#])#[\p{L}\p{N}_]+/gu;
const X_SINGLE = [
  [0, 4351],
  [8192, 8205],
  [8208, 8223],
  [8242, 8247],
];
const EMOJI = /[\u{1F000}-\u{10FFFF}\u2600-\u27BF]|\u200D|\uFE0F/u;

const segmenter = new Intl.Segmenter("en", { granularity: "grapheme" });
const graphemes = (text) => Array.from(segmenter.segment(text), ({ segment }) => segment);

function xWeight(cluster) {
  const code = cluster.codePointAt(0);
  return !EMOJI.test(cluster) && X_SINGLE.some(([low, high]) => low <= code && code <= high) ? 1 : 2;
}

/**
 * @param {string} text
 * @param {string} network
 * @returns {number} the length of the text as the network counts it
 */
function count(text, network) {
  const { counter } = LIMITS[network];
  if (!counter) {
    return graphemes(text).length;
  }
  const counted = counter === "mastodon" ? text.replace(MENTION, "@$1") : text;
  const links = counted.match(LINK)?.length ?? 0;
  const rest = graphemes(counted.replace(LINK, ""));
  return links * URL_WEIGHT + (counter === "x" ? rest.reduce((sum, cluster) => sum + xWeight(cluster), 0) : rest.length);
}

function dropExcessHashtags(text, allowed) {
  let seen = 0;
  const kept = text.replace(HASHTAG, (tag) => {
    seen += 1;
    return seen <= allowed ? tag : "";
  });
  return kept.replace(/[ \t]{2,}/g, " ").trim();
}

/**
 * @param {string} text
 * @param {string} network
 * @param {number} [reserve] characters to leave free
 * @returns {string} as many whole words as the network takes
 */
function shorten(text, network, reserve = 0) {
  const { characters, hashtags } = LIMITS[network];
  const tagged = hashtags ? dropExcessHashtags(text, hashtags) : text;
  const fits = (candidate) => count(candidate, network) <= characters - reserve;
  if (fits(tagged)) {
    return tagged;
  }
  const tokens = tagged.match(/\S+|\s+/g) ?? [];
  const start = (size) => tokens.slice(0, size).join("").trimEnd() + ELLIPSIS;
  let kept = 0;
  let refused = tokens.length + 1;
  while (refused - kept > 1) {
    const size = Math.floor((kept + refused) / 2);
    if (fits(start(size))) {
      kept = size;
    } else {
      refused = size;
    }
  }
  return start(kept);
}

const mentions = (text) => Array.from(text.matchAll(MENTION), ([mention]) => mention);

const hashtags = (text) => text.match(HASHTAG) ?? [];

function rewriteMentions(text, network) {
  if (FEDIVERSE.has(network)) {
    return text;
  }
  return text.replace(MENTION, network === "x" ? "$1" : "$1 (https://$2/@$1)");
}

/**
 * @param {string} template with the placeholders for the text and the address of the post
 * @param {string} text
 * @param {string} sourceUrl
 * @param {string} network
 * @returns {string} the text for the network, never longer than it takes
 */
function compose(template, text, sourceUrl, network) {
  const frame = template.replaceAll(SOURCE_URL, () => sourceUrl);
  const overhead = count(frame.replaceAll(TEXT, ""), network);
  const body = shorten(rewriteMentions(text, network), network, overhead);
  return frame.replaceAll(TEXT, () => body);
}

const transferable = ({ mime, size }, network) => !(network === "mastodon" && mime.startsWith("video/") && size > MASTODON_VIDEO_BYTES);

function profile(kinds) {
  if (kinds.has("video")) {
    return "video";
  }
  return kinds.size ? "image_post" : "short_text";
}

/**
 * @param {object} item a post of the source
 * @param {string} network
 * @param {string} template
 * @param {"review"|"auto"} mode
 * @returns {{title: string, text: string, profile: string, media: object[], draftOnly: boolean, skip: string}}
 *   `skip` says why the network gets nothing, and is empty when it gets the post
 */
function prepare(item, network, template, mode) {
  const body = item.title ? `${item.title}\n\n${item.text}`.trim() : item.text;
  const media = item.media
    .filter((medium) => transferable(medium, network))
    .map((medium) => ({ ...medium, jpeg: JPEG_ONLY.has(network) && medium.mime.startsWith("image/") }));
  const linked = media.length < item.media.length && !template.includes(SOURCE_URL);
  const unmappable = mentions(item.text).length > 0 && !FEDIVERSE.has(network);
  return {
    title: item.title || Array.from(body.split("\n", 1)[0]).slice(0, TITLE_CHARACTERS).join(""),
    text: compose(linked ? `${template}\n\n${SOURCE_URL}` : template, body, item.url, network),
    profile: profile(new Set(media.map(({ mime }) => mime.split("/", 1)[0]))),
    media,
    draftOnly: mode === "review" || Boolean(item.spoiler) || unmappable,
    skip: NEEDS_MEDIA.has(network) && !media.length ? `${network} accepts only posts with media` : "",
  };
}

module.exports = { NETWORKS: Object.keys(LIMITS), compose, count, hashtags, mentions, prepare, rewriteMentions, shorten };
