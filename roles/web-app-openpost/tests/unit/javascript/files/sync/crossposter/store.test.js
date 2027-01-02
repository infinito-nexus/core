"use strict";

const assert = require("node:assert/strict");
const { join } = require("node:path");
const test = require("node:test");

const { installed } = require("./_world");

const { store } = require(join(installed, "store.js"));

function connection(...rows) {
  const asked = [];
  return { asked, query: async (text, values) => (asked.push({ text, values }), { rows }) };
}

const placeholders = (text) => new Set(text.match(/\$\d+/g)).size;

test("every call binds exactly the values its statement asks for", async () => {
  const client = connection({ held: true });
  const queue = store(client);
  const calls = {
    lock: [],
    cursor: ["press", "mastodon https://microblog.example press"],
    open: ["mastodon"],
    advance: ["press", "mastodon https://microblog.example press", "101", []],
    update: ["1", { state: "drafted", publicationId: "pub-1", attempts: 1, error: "", next: new Date(0) }],
    resend: ["1", { attempts: 1, error: "", next: new Date(0) }],
    markNotified: ["1"],
  };
  assert.deepEqual(Object.keys(calls).sort(), Object.keys(queue).sort());
  for (const [name, values] of Object.entries(calls)) {
    await queue[name](...values);
    const { text, values: bound } = client.asked.at(-1);
    assert.equal(bound.length, placeholders(text), name);
    assert.ok(bound.every((value) => value !== undefined), name);
  }
});

test("a route that has no place yet is told apart from one that starts at zero", async () => {
  assert.equal(await store(connection()).cursor("press", "source"), null);
  assert.equal(await store(connection({ cursor: "0" })).cursor("press", "source"), "0");
});

test("the lock is held only when the database says so", async () => {
  assert.equal(await store(connection({ held: false })).lock(), false);
  assert.equal(await store(connection({ held: true })).lock(), true);
});
