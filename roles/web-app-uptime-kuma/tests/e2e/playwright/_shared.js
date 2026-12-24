const { expect } = require("@playwright/test");
const { readCspViolations } = require("./personas");

const EVAL_PROBE = { blockedURI: "eval", directive: "script-src" };
const INLINE_DATA = { blockedURI: "inline", directive: "script-src-elem" };

/** Assert that the browser blocked nothing on the page but what the app does without.
 *
 * @param {import("@playwright/test").Page} page page with the observer of `installCspViolationObserver`.
 * @param {{blockedURI: string, directive: string}[]} known blocks the page is built to survive.
 */
async function expectOnlyKnownBlocks(page, known) {
  const unknown = (await readCspViolations(page)).filter(
    ({ blockedURI, effectiveDirective }) =>
      !known.some((block) => block.blockedURI === blockedURI && block.directive === effectiveDirective),
  );
  expect(unknown, "the browser blocked something the page needs").toEqual([]);
}

module.exports = { EVAL_PROBE, INLINE_DATA, expectOnlyKnownBlocks };
