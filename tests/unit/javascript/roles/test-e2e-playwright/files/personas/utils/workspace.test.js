const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const Module = require("node:module");

const loadModule = Module._load;
Module._load = function (request, ...rest) {
  return request === "@playwright/test" ? { expect: () => ({}) } : loadModule.call(this, request, ...rest);
};

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../../..");
const { appLines, settledOutput } = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/workspace.js"));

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

function flushingOutput(...batches) {
  const reads = [];
  let flushed = 0;
  return {
    reads,
    read: async () => {
      const answer = batches.slice(0, flushed + 1).flat();
      reads.push(answer.length);
      flushed = Math.min(flushed + 1, batches.length - 1);
      return answer;
    },
  };
}

const noSleep = async () => {};

test("the last lines a late output flush writes after the finished status are read", async () => {
  const output = flushingOutput(entries("members.py: add"), entries("members.py: sync"), entries(REFUSAL));
  assert.equal(appLines(await output.read()).at(-1), "members.py: add");
  const settled = flushingOutput(entries("members.py: add"), entries("members.py: sync"), entries(REFUSAL));
  assert.equal(appLines(await settledOutput(settled.read, 0, noSleep)).at(-1), REFUSAL);
  assert.deepEqual(settled.reads, [1, 2, 3, 3]);
});

test("an output the first pause leaves unchanged is read twice and returned", async () => {
  const pauses = [];
  const output = flushingOutput(entries("members.py: add", REFUSAL));
  const settled = await settledOutput(output.read, 1234, async (ms) => pauses.push(ms));
  assert.deepEqual(appLines(settled), ["members.py: add", REFUSAL]);
  assert.deepEqual([output.reads, pauses], [[2, 2], [1234]]);
});

test("an output that never settles ends after the allowed reads with the last one", async () => {
  let count = 0;
  const growing = async () => entries(...Array.from({ length: ++count }, (_, i) => `line ${i}`));
  const settled = await settledOutput(growing, 0, noSleep, 3);
  assert.deepEqual([count, settled.length], [4, 4]);
});

test("a line the task never prints is still missing after the output settled", async () => {
  const output = flushingOutput(entries("members.py: add"));
  const settled = await settledOutput(output.read, 0, noSleep);
  assert.equal(appLines(settled).includes(REFUSAL), false);
});
