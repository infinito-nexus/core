const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const REPORTER = path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/last-failed-reporter.js");
const LastFailedReporter = require(REPORTER);
const { failedTestIds } = LastFailedReporter;

/**
 * A suite shaped like the one Playwright hands its reporters.
 *
 * Args:
 *   type: root, project, file or describe.
 *   mode: its `_parallelMode`, undefined to leave the field out.
 *   entries: its child suites and tests, in order.
 */
function suite(type, mode, entries) {
  const node = { type, entries };
  if (mode !== undefined) node._parallelMode = mode;
  node.allTests = () => entries.flatMap((entry) => (entry.allTests ? entry.allTests() : [entry]));
  for (const entry of entries) entry.parent = node;
  return node;
}

/**
 * A test shaped like Playwright's TestCase after a run.
 *
 * Args:
 *   id: its id.
 *   outcome: expected, unexpected, flaky or skipped.
 *   statuses: the status of each of its results.
 *   expectedStatus: passed, or skipped for a test the spec skips.
 */
function testCase(id, outcome, statuses, expectedStatus = "passed") {
  return {
    id,
    expectedStatus,
    results: statuses.map((status) => ({ status })),
    outcome: () => outcome,
    ok: () => outcome === "expected" || outcome === "flaky" || outcome === "skipped",
  };
}

function run(files) {
  return failedTestIds(suite("root", "none", [suite("project", "none", files)])).sort();
}

function serialGroupRun(ids) {
  return ids(
    suite("root", "none", [
      suite("project", "none", [
        suite("file", "none", [
          testCase("alone", "expected", ["passed"]),
          suite("describe", "serial", [
            testCase("setup", "expected", ["passed", "passed"]),
            testCase("broken", "unexpected", ["failed", "failed"]),
            testCase("tail", "skipped", ["skipped"]),
          ]),
        ]),
      ]),
    ]),
  ).sort();
}

/**
 * Load the reporter with one piece of its source replaced, for a negative control.
 *
 * Args:
 *   from: text the reporter holds exactly once.
 *   to: its replacement.
 */
function mutated(from, to) {
  const source = fs.readFileSync(REPORTER, "utf8");
  assert.equal(source.split(from).length, 2, `the reporter no longer holds ${from} once`);
  const module = { exports: {} };
  vm.runInNewContext(source.replace(from, to), { module, exports: module.exports, require });
  return (root) => Array.from(module.exports.failedTestIds(root));
}

test("a failed test in a default-mode file reruns alone, passed and skipped tests stay out", () => {
  assert.deepEqual(
    run([
      suite("file", "none", [
        testCase("claims-target", "expected", ["passed"]),
        testCase("flaky", "flaky", ["failed", "passed"]),
        testCase("broken", "unexpected", ["failed", "failed", "failed"]),
        testCase("skipped-by-spec", "skipped", ["skipped"], "skipped"),
      ]),
    ]),
    ["broken"],
  );
});

test("tests the run never finished rerun: not started after max-failures, or interrupted", () => {
  assert.deepEqual(
    run([
      suite("file", "none", [
        testCase("passed", "expected", ["passed"]),
        testCase("never-started", "skipped", []),
        testCase("interrupted", "skipped", ["interrupted"]),
      ]),
    ]),
    ["interrupted", "never-started"],
  );
});

test("a failure in a serial group reruns the whole group, including the tests that passed before it", () => {
  assert.deepEqual(serialGroupRun(failedTestIds), ["broken", "setup", "tail"]);
});

test("a serial file reruns whole and the outermost serial suite wins over a nested one", () => {
  assert.deepEqual(
    run([
      suite("file", "serial", [
        testCase("first", "expected", ["passed"]),
        suite("describe", "serial", [testCase("nested", "unexpected", ["failed"])]),
      ]),
      suite("file", "none", [testCase("other-file", "expected", ["passed"])]),
    ]),
    ["first", "nested"],
  );
});

test("a suite without the private mode field reruns the failed test's whole file", () => {
  assert.deepEqual(
    run([
      suite("file", undefined, [
        testCase("before", "expected", ["passed"]),
        suite("describe", undefined, [testCase("broken", "unexpected", ["failed"])]),
      ]),
      suite("file", undefined, [testCase("other-file", "expected", ["passed"])]),
    ]),
    ["before", "broken"],
  );
});

test("a green run records no test to rerun", () => {
  assert.deepEqual(run([suite("file", "none", [testCase("passed", "expected", ["passed"])])]), []);
});

test("onEnd writes the record --last-failed-file reads and leaves no partial file", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "last-failed-"));
  const outputFile = path.join(dir, "reports", "last-failed.json");
  const reporter = new LastFailedReporter({ outputFile });
  reporter.onBegin({}, suite("root", "none", [suite("file", "none", [testCase("broken", "unexpected", ["failed"])])]));
  await reporter.onEnd({ status: "failed" });
  assert.deepEqual(JSON.parse(fs.readFileSync(outputFile, "utf8")), { status: "failed", failedTests: ["broken"] });
  assert.deepEqual(fs.readdirSync(path.dirname(outputFile)), ["last-failed.json"]);
  fs.rmSync(dir, { recursive: true });
});

test("a reporter without an output file refuses to start", () => {
  assert.throws(() => new LastFailedReporter({}), /needs an outputFile/);
});

test("negative control: without the serial expansion the group's passed setup test is dropped", () => {
  const perTest = mutated('else if (suite._parallelMode === "serial") scope = suite;', "else scope = scope;");
  assert.deepEqual(serialGroupRun(perTest), ["broken", "tail"]);
});

test("negative control: counting only failed tests drops the tests max-failures never started", () => {
  const failedOnly = mutated('if (test.outcome() !== "skipped") return false;', "return false;");
  const neverStarted = () => suite("root", "none", [suite("file", "none", [testCase("never-started", "skipped", [])])]);
  assert.deepEqual(failedTestIds(neverStarted()), ["never-started"]);
  assert.deepEqual(failedOnly(neverStarted()), []);
});
