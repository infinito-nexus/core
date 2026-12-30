"use strict";

const assert = require("node:assert/strict");
const { mkdirSync, mkdtempSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const { load } = require("../../../../../files/javascript/engine/loader");

test("a new version of the rules is loaded without a restart, with all its files", (context) => {
  const directory = mkdtempSync(join(tmpdir(), "nodered-"));
  context.after(() => rmSync(directory, { recursive: true, force: true }));
  mkdirSync(join(directory, "a-b"));
  writeFileSync(join(directory, "a-b", "index.js"), 'module.exports = () => ({ version: require("./version") });');
  writeFileSync(join(directory, "a-b", "version.js"), "module.exports = 1;");
  assert.equal(load(directory, "a-b").version, 1);
  writeFileSync(join(directory, "a-b", "version.js"), "module.exports = 2;");
  assert.equal(load(directory, "a-b").version, 2);
});

test("the name of a sync leads to no other folder", () => {
  [undefined, "", "..", "a/../b", "A-b"].forEach((id) => assert.throws(() => load("/nowhere", id), /name of a sync/));
});
