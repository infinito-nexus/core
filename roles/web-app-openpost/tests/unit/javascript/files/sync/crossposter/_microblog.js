"use strict";

const account = require("./fixtures/mastodon/account.json");

const byAge = (left, right) => Number(BigInt(left.id) - BigInt(right.id));

/**
 * Answers as Mastodon does: the page next to min_id, newest first.
 * @param {object[]} known the statuses of its one account; a test may add more
 */
function microblog(known) {
  const calls = [];
  const request = async (url, { headers }) => {
    const { pathname, searchParams } = new URL(url);
    calls.push({ path: pathname, query: Object.fromEntries(searchParams), headers });
    if (pathname === "/api/v1/accounts/lookup") {
      return { json: account };
    }
    if (pathname.startsWith("/api/v1/statuses/")) {
      return { json: known.find(({ id }) => pathname.endsWith(`/${id}`)) };
    }
    const newer = known.filter(({ id }) => BigInt(id) > BigInt(searchParams.get("min_id") ?? 0)).sort(byAge);
    const limit = Number(searchParams.get("limit"));
    return { json: (searchParams.has("min_id") ? newer.slice(0, limit) : newer.slice(-limit)).reverse() };
  };
  return { calls, known, request };
}

/** @returns {object} a public status with this number as its id and in its text */
const status = (number, changes = {}) => ({
  id: String(number),
  uri: `https://microblog.example/users/press/statuses/${number}`,
  url: `https://microblog.example/@press/${number}`,
  content: `<p>Post ${number}</p>`,
  visibility: "public",
  tags: [],
  media_attachments: [],
  ...changes,
});

module.exports = { microblog, status };
