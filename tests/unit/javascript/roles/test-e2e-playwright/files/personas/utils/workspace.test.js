const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const Module = require("node:module");

const loadModule = Module._load;
Module._load = function (request, ...rest) {
  return request === "@playwright/test" ? { expect: () => ({}) } : loadModule.call(this, request, ...rest);
};

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../../..");
const { appLines } = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/workspace.js"));

Module._load = loadModule;

const TRAILER = "Unable to launch the application. Please contact your system administrator for assistance.";
const REFUSAL = '{"workspace":"x","refused":"not_first"}';

function entries(...texts) {
  return texts.map((output) => ({ output }));
}

test("a refusal stays the last line once the runner's exit trailer follows it", () => {
  assert.deepEqual(appLines(entries("members.py: add", REFUSAL, TRAILER)), ["members.py: add", REFUSAL]);
});

test("a run without the trailer keeps every line", () => {
  assert.deepEqual(appLines(entries("members.py: add", REFUSAL)), ["members.py: add", REFUSAL]);
});

test("the trailer is kept when the application printed it before its own last line", () => {
  assert.deepEqual(appLines(entries(TRAILER, REFUSAL)), [TRAILER, REFUSAL]);
});

test("blank lines and padding are dropped before the trailer is looked for", () => {
  assert.deepEqual(appLines(entries(`  ${REFUSAL} `, "", `${TRAILER}\n`)), [REFUSAL]);
});
