"use strict";

const assert = require("node:assert/strict");
const { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const { tidy } = require("../../../../../files/javascript/lock/start");

const now = new Date(0);

function folder(context) {
  const data = mkdtempSync(join(tmpdir(), "nodered-"));
  context.after(() => rmSync(data, { recursive: true, force: true }));
  mkdirSync(join(data, "node_modules"));
  return data;
}

test("a sign-in from before the start counts no longer, whether the lock is open or closed", (context) => {
  const data = folder(context);
  [true, false].forEach((open) => {
    writeFileSync(join(data, ".sessions.json"), '{"token":{"scope":["*"]}}');
    assert.equal(tidy(data, { open, now }), null);
    assert.equal(existsSync(join(data, ".sessions.json")), false);
  });
});

test("with the lock closed no program a person left is loaded, and it is kept for a look", (context) => {
  const data = folder(context);
  mkdirSync(join(data, "nodes"));
  writeFileSync(join(data, "nodes", "left.js"), "theirs");
  assert.equal(tidy(data, { open: true, now }), null);
  assert.equal(existsSync(join(data, "nodes", "left.js")), true);

  const saved = tidy(data, { open: false, now });
  assert.equal(existsSync(join(data, "nodes")), false);
  assert.equal(readFileSync(join(saved, "nodes", "left.js"), "utf8"), "theirs");
  assert.deepEqual(readdirSync(saved), ["nodes"]);
  assert.equal(tidy(data, { open: false, now }), null);
});
