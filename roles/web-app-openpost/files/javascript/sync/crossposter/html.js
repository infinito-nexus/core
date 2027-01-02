"use strict";

const TOKEN = /<!--[\s\S]*?-->|<(\/?)([a-z][a-z0-9]*)((?:"[^"]*"|'[^']*'|[^'">])*)>/gi;
const ATTRIBUTE = /([a-z-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))/gi;
const REFERENCE = /&(?:#(\d{1,7})|#x([0-9a-f]{1,6})|(amp|lt|gt|quot|apos|nbsp));/gi;
const NAMED = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\u00a0" };
const LAST_CODE_POINT = 0x10ffff;

function character(reference, decimal, hexadecimal, name) {
  if (name) {
    return NAMED[name.toLowerCase()];
  }
  const code = decimal ? Number.parseInt(decimal, 10) : Number.parseInt(hexadecimal, 16);
  return code > 0 && code <= LAST_CODE_POINT ? String.fromCodePoint(code) : reference;
}

const decode = (text) => text.replace(REFERENCE, character);

const attributes = (raw) =>
  Object.fromEntries(Array.from(raw.matchAll(ATTRIBUTE), ([, name, double, single, bare]) => [name.toLowerCase(), decode(double ?? single ?? bare)]));

function linkText({ class: classes = "", href = "" }, text) {
  const kinds = classes.split(/\s+/);
  if (kinds.includes("hashtag")) {
    return text;
  }
  if (kinds.includes("mention") && text.startsWith("@")) {
    const host = href.replace(/^https?:\/\/([^/]+)\/.*$/, "$1");
    return text.slice(1).includes("@") ? text : `${text}@${host}`;
  }
  return href || text;
}

/**
 * @param {string} html the content of a post as Mastodon and Pixelfed send it
 * @returns {string} its text, with whole addresses for links and with the server behind each mention
 */
function htmlToText(html) {
  const parts = [];
  let link = null;
  let from = 0;
  const say = (text) => (link ? link.parts : parts).push(text);
  for (const token of html.matchAll(TOKEN)) {
    const [whole, closing, name = "", rest] = token;
    const tag = name.toLowerCase();
    say(decode(html.slice(from, token.index)));
    from = token.index + whole.length;
    if (tag === "a" && closing) {
      const closed = link;
      link = null;
      say(closed ? linkText(closed.attributes, closed.parts.join("")) : "");
    } else if (tag === "a") {
      link = { attributes: attributes(rest), parts: [] };
    } else if (tag === "br") {
      parts.push("\n");
    } else if (tag === "p" && !closing && parts.length) {
      parts.push("\n\n");
    }
  }
  say(decode(html.slice(from)));
  return parts.join("").trim();
}

module.exports = { htmlToText };
