"use strict";

const assert = require("node:assert/strict");
const { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const { syncFiles } = require("../../../../../files/javascript/lock/syncs");

function folder(context) {
  const directory = join(mkdtempSync(join(tmpdir(), "nodered-")), "syncs");
  context.after(() => rmSync(join(directory, ".."), { recursive: true, force: true }));
  return directory;
}

test("before the first sync there is none", (context) => {
  assert.deepEqual(syncFiles(folder(context)).installed(), []);
});

test("a new version replaces the folder, so that no old module stays beside it", (context) => {
  const directory = folder(context);
  const files = syncFiles(directory);
  files.install("a-b", { "index.js": "1", "map/people.js": "2", "sql/find.sql": "SELECT 1" });
  assert.equal(readFileSync(join(directory, "a-b", "sql", "find.sql"), "utf8"), "SELECT 1");
  files.install("a-b", { "index.js": "3" });
  assert.deepEqual(files.installed(), ["a-b"]);
  assert.deepEqual(readdirSync(join(directory, "a-b")), ["index.js"]);
  assert.equal(readFileSync(join(directory, "a-b", "index.js"), "utf8"), "3");
});

test("a file somebody changed, added or took away is found", (context) => {
  const directory = folder(context);
  const files = syncFiles(directory);
  const given = { "index.js": "1", "map/people.js": "2" };
  assert.equal(files.holds("a-b", given), false);
  files.install("a-b", given);
  assert.equal(files.holds("a-b", given), true);
  writeFileSync(join(directory, "a-b", "map", "people.js"), "3");
  assert.equal(files.holds("a-b", given), false);
  files.install("a-b", given);
  writeFileSync(join(directory, "a-b", "map", "more.js"), "");
  assert.equal(files.holds("a-b", given), false);
  files.install("a-b", { "index.js": "1" });
  assert.equal(files.holds("a-b", given), false);
});

test("a sync that is refused leaves the installed one alone", (context) => {
  const directory = folder(context);
  const files = syncFiles(directory);
  files.install("a-b", { "index.js": "1" });
  assert.throws(() => files.install("a-b", { "index.js": "2", "../c/index.js": "2" }), /no file of a sync/);
  assert.equal(readFileSync(join(directory, "a-b", "index.js"), "utf8"), "1");
  assert.equal(existsSync(join(directory, "c")), false);
});

test("a removed sync leaves nothing", (context) => {
  const files = syncFiles(folder(context));
  files.install("a-b", { "index.js": "1" });
  files.remove("a-b");
  assert.deepEqual(files.installed(), []);
  assert.throws(() => files.remove("../a-b"), /no name of a sync/);
});
