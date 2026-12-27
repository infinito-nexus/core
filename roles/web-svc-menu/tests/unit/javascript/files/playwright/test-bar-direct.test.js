const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPECS = path.join(PROJECT_ROOT, "roles/web-svc-menu/tests/e2e/playwright");
const SIGN_IN_CONSOLE = "https://auth.example.org/";
const NEXT_ROLE = "https://claw.example.org/";
const CLOUD = "https://cloud.example.org/";

/**
 * Args:
 *   barHosts: how many bar hosts each start page carries.
 *   landings: the address a start page sends a guest on to, per start page that does.
 *
 * Returns:
 *   A browser context stand-in: the console of the sign-in leaves for its login form on its own after its load event,
 *   and that aborts every navigation the same page starts meanwhile.
 */
function fakeContext(barHosts, landings = {}) {
  const opened = [];
  const newPage = async () => {
    let leaving = false;
    let shown = "about:blank";
    return {
      goto: async (url) => {
        if (leaving) throw new Error(`page.goto: net::ERR_ABORTED at ${url}`);
        opened.push(url);
        shown = landings[url] ?? url;
        leaving = url === SIGN_IN_CONSOLE;
      },
      url: () => shown,
      waitForLoadState: async () => undefined,
      barHosts,
    };
  };
  return { newPage, opened };
}

/**
 * Args:
 *   off: the entries of MENU_OFF_ROLES_JSON.
 *   targets: the entries of MENU_TARGET_ROLES_JSON.
 *
 * Returns:
 *   The body of the test that covers the roles with the bar switched off.
 */
function offRolesTest(off, targets = []) {
  const bodies = [];
  const define = (title, body) => bodies.push({ title, body });
  define.skip = () => undefined;
  const expect = (found) => ({ toHaveCount: async (count) => assert.equal(found, count) });
  const lists = { MENU_OFF_ROLES_JSON: off, MENU_TARGET_ROLES_JSON: targets, MENU_FRAME_ROLES_JSON: [] };
  const helpers = loadInternals(
    path.join(SPECS, "_bar.js"),
    ["env", "shownTarget"],
    { "./personas": { decodeDotenvJsonList: (value, name) => lists[name], decodeDotenvQuotedValue: () => "" } },
    { URL },
  );
  const { register } = loadInternals(
    path.join(SPECS, "test-bar-direct.js"),
    ["register"],
    {
      "@playwright/test": { test: define, expect },
      "./personas": { gotoOnion: (page, url) => page.goto(url) },
      "./_bar": { ...helpers, bar: (page) => page.barHosts },
    },
    {},
  );
  register();
  return bodies.find(({ title }) => title.includes("services.menu off")).body;
}

const OFF = [
  { id: "web-app-keycloak", url: SIGN_IN_CONSOLE },
  { id: "web-app-openclaw", url: NEXT_ROLE },
];
const CLOUD_OFF = [{ id: "web-app-nextcloud", url: CLOUD }];
const SIGN_IN_WITH_BAR = [{ id: "web-app-keycloak", url: SIGN_IN_CONSOLE, folded: false }];
const SENT_TO_SIGN_IN = { [CLOUD]: `${SIGN_IN_CONSOLE}realms/main/login` };

test("the sign-in redirect of one start page does not abort the load of the next role", async () => {
  const context = fakeContext(0);
  await offRolesTest(OFF)({ context, page: await context.newPage() });
  assert.deepEqual(context.opened, [SIGN_IN_CONSOLE, NEXT_ROLE]);
});

test("a bar on a role that switched it off is still a failure", async () => {
  const context = fakeContext(1);
  await assert.rejects(offRolesTest(OFF)({ context, page: await context.newPage() }), assert.AssertionError);
});

test("the bar of the sign-in does not count for the role that sent the guest there", async () => {
  await offRolesTest(CLOUD_OFF, SIGN_IN_WITH_BAR)({ context: fakeContext(1, SENT_TO_SIGN_IN) });
});

test("a bar on the own page of that role is a failure although the sign-in has one", async () => {
  await assert.rejects(offRolesTest(CLOUD_OFF, SIGN_IN_WITH_BAR)({ context: fakeContext(1) }), assert.AssertionError);
});

test("a bar on a sign-in that switched it off as well is a failure", async () => {
  await assert.rejects(offRolesTest(CLOUD_OFF)({ context: fakeContext(1, SENT_TO_SIGN_IN) }), assert.AssertionError);
});
