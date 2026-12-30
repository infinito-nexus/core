"use strict";

const { readFileSync } = require("node:fs");
const { join } = require("node:path");

/** The sidecar that ran before Node-RED holds this lock alone for as long as it runs. */
const LOCK_ID = "4103270041";

const statement = (name) => readFileSync(join(__dirname, "sql", `${name}.sql`), "utf8");

/** @param {{query: Function}} client */
function store(client) {
  const run = async (name, values) => (await client.query(statement(name), values)).rows;

  return {
    lock: async () => (await run("try_lock", [LOCK_ID]))[0].held,

    /** @returns {Promise<string|null>} null for a route that has not started, or that follows another source now */
    cursor: async (route, source) => (await run("cursor", [route, source]))[0]?.cursor ?? null,

    /** @returns {Promise<object[]>} the posts of a platform that wait, are open in OpenPost or failed without a report */
    open: (platform) => run("open_items", [platform]),

    /** @param {{target: string, network: string, payload: object}[]} entries queued together with the cursor, or not at all */
    advance: (route, source, cursor, entries) => run("advance", [route, source, cursor, JSON.stringify(entries)]),

    update: (id, { state, publicationId, attempts, error, next }) => run("update_item", [id, state, publicationId, attempts, error, next]),

    resend: (id, { attempts, error, next }) => run("resend_item", [id, attempts, error, next]),

    markNotified: (id) => run("mark_notified", [id]),
  };
}

module.exports = { store };
