"use strict";

const { COLLECTION } = require("./mapping");

/**
 * @param {object} helpers of the engine
 * @param {string} url of the PDS
 */
function pds({ PublicError, request }, url) {
  async function all(method, parameters, name) {
    const items = [];
    let cursor;
    do {
      const query = new URLSearchParams({ ...parameters, ...(cursor && { cursor }) });
      const { json } = await request(`${url}/xrpc/${method}?${query}`);
      const page = json?.[name];
      if (!Array.isArray(page)) {
        throw new PublicError(`The PDS answered ${method} without a list of ${name}`);
      }
      items.push(...page);
      cursor = page.length > 0 && json.cursor;
    } while (cursor);
    return items;
  }

  return {
    repositories: () => all("com.atproto.sync.listRepos", { limit: 1000 }, "repos"),
    records: (did) => all("com.atproto.repo.listRecords", { repo: did, collection: COLLECTION, limit: 100 }, "records"),
  };
}

module.exports = { pds };
