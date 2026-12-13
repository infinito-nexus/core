const fs = require("fs");
const path = require("path");

/**
 * Args:
 *   test: a Playwright reporter TestCase.
 *
 * Returns:
 *   Whether the test failed or never finished.
 */
function unfinished(test) {
  if (!test.ok()) return true;
  if (test.outcome() !== "skipped") return false;
  return (
    test.expectedStatus !== "skipped" ||
    !test.results.length ||
    test.results.some((result) => result.status === "interrupted")
  );
}

/**
 * Args:
 *   test: a Playwright reporter TestCase.
 *
 * Returns:
 *   The outermost serial suite around the test, its file suite when the
 *   mode cannot be read, or null when the test runs on its own.
 */
function rerunScope(test) {
  let scope = null;
  let file = null;
  let known = true;
  for (let suite = test.parent; suite; suite = suite.parent) {
    if (suite.type === "file") file = suite;
    if (typeof suite._parallelMode !== "string") known = false;
    else if (suite._parallelMode === "serial") scope = suite;
  }
  return known ? scope : file;
}

/**
 * Args:
 *   suite: the root suite of the run.
 *
 * Returns:
 *   The ids of the unfinished tests, each with every test of its scope.
 */
function failedTestIds(suite) {
  const ids = new Set();
  for (const test of suite.allTests()) {
    if (!unfinished(test)) continue;
    const scope = rerunScope(test);
    for (const member of scope ? scope.allTests() : [test]) ids.add(member.id);
  }
  return [...ids];
}

class LastFailedReporter {
  /**
   * Args:
   *   options.outputFile: where the run's last-run JSON lands, in the shape
   *     `--last-failed-file` reads.
   */
  constructor(options = {}) {
    if (!options.outputFile) throw new Error("last-failed-reporter needs an outputFile");
    this.outputFile = options.outputFile;
    this.suite = null;
  }

  printsToStdio() {
    return false;
  }

  onBegin(config, suite) {
    this.suite = suite;
  }

  async onEnd(result) {
    if (!this.suite) return;
    const record = { status: result.status, failedTests: failedTestIds(this.suite) };
    const partial = `${this.outputFile}.partial`;
    await fs.promises.mkdir(path.dirname(this.outputFile), { recursive: true });
    await fs.promises.writeFile(partial, JSON.stringify(record, null, 2));
    await fs.promises.rename(partial, this.outputFile);
  }
}

module.exports = LastFailedReporter;
module.exports.failedTestIds = failedTestIds;
