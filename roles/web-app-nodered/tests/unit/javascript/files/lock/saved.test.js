"use strict";

const assert = require("node:assert/strict");
const { mkdtempSync, rmSync, statSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const { savedFolder } = require("../../../../../files/javascript/lock/saved");

test("each point in time gets a folder only Node-RED can open", (context) => {
  const data = mkdtempSync(join(tmpdir(), "nodered-"));
  context.after(() => rmSync(data, { recursive: true, force: true }));
  const folders = [0, 1].map((time) => savedFolder(data, new Date(time)));
  assert.equal(new Set(folders).size, 2);
  folders.forEach((folder) => {
    assert.equal(statSync(folder).mode & 0o077, 0);
    assert.doesNotMatch(folder.slice(data.length), /:/);
  });
});
