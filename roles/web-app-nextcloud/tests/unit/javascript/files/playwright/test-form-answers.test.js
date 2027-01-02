const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPECS = path.join(PROJECT_ROOT, "roles/web-app-nextcloud/tests/e2e/playwright");
const BASE = "https://next.example.org/";
const LOCAL = "admin";
const DIRECTORY = "admin_2769";
const FORM = { owner: LOCAL, title: "Ask us", notice: "It becomes a ticket.", group: "Users", fields: { title: "What?", mail: "Mail", text: ["More"] } };

const expect = (actual, message) => ({
  toBe: (wanted) => assert.equal(actual, wanted, message),
  toBeLessThan: (limit) => assert.ok(actual < limit, message),
  toMatchObject: () => undefined,
  toContain: () => undefined,
});
expect.poll = (ask) => ({ toBe: async (wanted) => assert.equal(await ask(), wanted) });

/**
 * Args:
 *   form: the form of the settings.
 *
 * Returns:
 *   the owner of every form a visitor answered while the Zammad test of the spec ran.
 */
async function ownersOfAnsweredForms(form) {
  const answered = [];
  let session;
  let owner;
  const page = {
    evaluate: async (send, { url, method }) => {
      const created = method === "POST" && url.endsWith("/forms");
      if (created) owner = session;
      const data = method === "GET" ? [] : { id: 1, ownerId: owner, shareWith: "link" };
      return { status: 200, json: { ocs: { data } } };
    },
    waitForTimeout: async () => undefined,
  };
  const context = {
    newPage: async () => page,
    close: async () => undefined,
    dispose: async () => undefined,
    fetch: async (url) => ({
      ok: () => true,
      status: () => 200,
      json: async () => (url.includes("ticket_articles") ? [{ body: "", type: "note" }] : [{ id: 1 }]),
    }),
  };
  const modules = {
    "@playwright/test": { expect, request: { newContext: async () => context } },
    "./personas": {
      decodeDotenvJsonList: () => [form],
      decodeDotenvQuotedValue: (value) => value,
      gotoOnion: async () => undefined,
      requireDotenvValue: () => BASE,
    },
    "./timeouts": { resolveTimeout: (ms) => ms },
  };
  const { formsOf } = loadInternals(path.join(SPECS, "_form.js"), ["formsOf"], modules, { URL });
  const tests = [];
  const declare = Object.assign((title, body) => tests.push({ title, body }), { skip: () => undefined, setTimeout: () => undefined });
  const spec = { URL, URLSearchParams };
  loadInternals(
    path.join(SPECS, "test-form-answers.js"),
    [],
    {
      ...modules,
      "@playwright/test": { ...modules["@playwright/test"], test: declare },
      "./_form": { formsOf, answer: async () => answered.push(owner) },
    },
    spec,
  );
  spec.module.exports.register({
    env: { nextcloudBaseUrl: BASE },
    loginToStandaloneNextcloud: async () => {
      session = DIRECTORY;
    },
    loginAsLocalAdministrator: async () => {
      session = LOCAL;
    },
    logoutStandaloneNextcloud: async () => undefined,
  });
  await tests.find(({ title }) => title.includes("Zammad")).body({ browser: { newContext: async () => context } });
  return answered;
}

test("the visitor answers a form of the account the settings of the sync name", async () => {
  assert.deepEqual(await ownersOfAnsweredForms(FORM), [LOCAL]);
});

test("a form of another account stops the test before anybody waits for the sync", async () => {
  await assert.rejects(ownersOfAnsweredForms({ ...FORM, owner: "somebody" }), /the account that owns the form/);
});
