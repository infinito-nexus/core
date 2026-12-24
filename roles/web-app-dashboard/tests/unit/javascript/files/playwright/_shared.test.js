const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const { DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));

const IMPRINT = `https://html.${DOMAIN}/imprint.html`;
const LOOKS = 3;

/**
 * Args:
 *   actual: the value under assertion, or the block toPass retries.
 *   message: the failure message.
 *
 * Returns:
 *   The matchers expectFrameLoaded calls. toPass runs its block up to LOOKS times and rethrows the last failure.
 */
function expect(actual, message) {
  return {
    toMatch: (pattern) => assert.match(actual, pattern, message),
    toPass: async () => {
      for (let look = 1; ; look += 1) {
        try {
          return await actual();
        } catch (error) {
          if (look === LOOKS) {
            throw error;
          }
        }
      }
    },
  };
}

const { expectFrameLoaded } = loadInternals(
  path.join(PROJECT_ROOT, "roles/web-app-dashboard/tests/e2e/playwright/_shared.js"),
  ["expectFrameLoaded"],
  {
    "./fixtures/onion-test": { expect },
    "./timeouts": { resolveTimeout: (ms) => ms },
  },
  {},
);

/**
 * Args:
 *   urls: the frame's URL at each look, null while the iframe has no frame; the last one stays.
 *
 * Returns:
 *   A page whose iframe shows them.
 */
function embedding(urls) {
  const contentFrame = async () => {
    const url = urls.length > 1 ? urls.shift() : urls[0];
    return url === null ? null : { url: () => url };
  };
  return { locator: () => ({ first: () => ({ elementHandle: async () => ({ contentFrame }) }) }) };
}

test("a page passes once its document arrives", async () => {
  await expectFrameLoaded(embedding([null, "about:blank", IMPRINT]), IMPRINT);
});

test("a login page on another host counts as loaded", async () => {
  await expectFrameLoaded(embedding([`https://auth.${DOMAIN}/realms/example`]), IMPRINT);
});

for (const [sight, url] of [
  ["a page Chromium refuses to frame", "chrome-error://chromewebdata/"],
  ["a page Firefox refuses to frame", ""],
  ["an iframe without a frame", null],
]) {
  test(`${sight} fails and is named`, async () => {
    await assert.rejects(expectFrameLoaded(embedding(["about:blank", url]), IMPRINT), (error) =>
      error.message.includes(IMPRINT),
    );
  });
}
