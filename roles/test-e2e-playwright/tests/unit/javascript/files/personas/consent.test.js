const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { forgetSessions } = require(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/consent.js"),
);

/**
 * Args:
 *   cookies: names of the cookies the browser holds.
 *
 * Returns:
 *   A browser context that keeps its cookie names in `held`.
 */
function contextWith(cookies) {
  const context = {
    held: cookies,
    clearCookies: async () => (context.held = []),
    addCookies: async (added) => context.held.push(...added.map(({ name }) => name)),
  };
  return context;
}

test("forgetting the sessions keeps only the answer to the popup", async (t) => {
  t.after(() => delete process.env.LEGAL_CHECK_JSON);
  const facts = { consent_cookie: { name: "consent", domains: ["example.test"] } };
  for (const [raw, held] of [[JSON.stringify(facts), ["consent"]], ["", []]]) {
    process.env.LEGAL_CHECK_JSON = raw;
    const context = contextWith(["session"]);
    await forgetSessions(context);
    assert.deepEqual(context.held, held);
  }
});
