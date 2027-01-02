"use strict";

const { htmlToText } = require("./html");
const { typeOf } = require("./types");

const PAGE_SIZE = 40;
const MAX_PAGES = 5;
const NOTHING_YET = "0";
const FILTERS = {
  mastodon: { exclude_replies: "true", exclude_reblogs: "true" },
  pixelfed: { exclude_replies: "true" },
};

/**
 * @param {object} status as the API of Mastodon describes it
 * @param {string} platform
 * @returns {object} the post in the form the queue keeps
 */
const parseStatus = (status, platform) => ({
  uri: status.uri,
  url: status.url || status.uri,
  platform,
  text: htmlToText(status.content || ""),
  visibility: status.visibility || "",
  tags: (status.tags ?? []).map(({ name }) => name || ""),
  media: (status.media_attachments ?? []).map((attachment) => ({
    url: attachment.url || "",
    mime: typeOf(attachment),
    description: attachment.description || "",
    size: 0,
  })),
  in_reply_to: String(status.in_reply_to_id || ""),
  reblog: Boolean(status.reblog),
  spoiler: status.spoiler_text || "",
  application: status.application?.name || "",
  title: "",
  cursor: String(status.id),
});

const byAge = (left, right) => Number(BigInt(left.id) - BigInt(right.id));

/**
 * @param {{platform: string, base_url: string, account: string, token: string}} source an account of Mastodon or Pixelfed
 * @param {{request: Function}} helpers
 */
function mastodon({ platform, base_url, account, token }, { request }) {
  const headers = { Authorization: `Bearer ${token}` };
  const get = async (path, query = {}) => (await request(`${base_url}${path}?${new URLSearchParams(query)}`, { headers })).json;
  let known;
  const statuses = async (query) => {
    known ??= (await get("/api/v1/accounts/lookup", { acct: account })).id;
    return get(`/api/v1/accounts/${known}/statuses`, query);
  };

  return {
    headers,

    async newestCursor() {
      const [newest] = await statuses({ limit: "1" });
      return newest ? String(newest.id) : NOTHING_YET;
    },

    refresh: async (item) => parseStatus(await get(`/api/v1/statuses/${item.cursor}`), platform),

    async fetch(cursor) {
      const items = [];
      let last = cursor;
      let more = true;
      for (let page = 0; page < MAX_PAGES && more; page += 1) {
        const found = (await statuses({ min_id: last, limit: String(PAGE_SIZE), ...FILTERS[platform] })).sort(byAge);
        items.push(...found.map((status) => parseStatus(status, platform)));
        last = items.at(-1)?.cursor ?? last;
        more = found.length === PAGE_SIZE;
      }
      return items;
    },
  };
}

module.exports = { mastodon, parseStatus };
