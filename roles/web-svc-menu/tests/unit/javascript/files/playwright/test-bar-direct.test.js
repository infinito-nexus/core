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
      locator: () => ({ hosts: barHosts }),
    };
  };
  return { newPage, opened };
}

/**
 * Args:
 *   title: a part of the title of the test to return.
 *   lists: the role lists by their env key; a missing one is empty.
 *   expect: the assertion stand-in of the specs.
 *   dashboardUrl: the dashboard address of the pass.
 *
 * Returns:
 *   The body of that test of test-bar-direct.js.
 */
function specBody(title, lists, expect, dashboardUrl = "") {
  const bodies = [];
  const define = (name, body) => bodies.push({ name, body });
  define.skip = () => undefined;
  const playwright = { test: define, expect };
  const personas = {
    decodeDotenvJsonList: (value, name) => lists[name] ?? [],
    decodeDotenvQuotedValue: () => dashboardUrl,
    gotoOnion: (page, url) => page.goto(url),
  };
  const helpers = loadInternals(
    path.join(SPECS, "_bar.js"),
    ["FOLD_KEY", "HOST", "bar", "env", "openTarget", "shownTarget"],
    { "@playwright/test": playwright, "./personas": personas },
    { URL },
  );
  const { register } = loadInternals(
    path.join(SPECS, "test-bar-direct.js"),
    ["register"],
    { "@playwright/test": playwright, "./personas": personas, "./_bar": helpers },
    { URL },
  );
  register();
  return bodies.find(({ name }) => name.includes(title)).body;
}

/**
 * Args:
 *   off: the entries of MENU_OFF_ROLES_JSON.
 *   targets: the entries of MENU_TARGET_ROLES_JSON.
 *   landings: the entries of MENU_LANDING_ROLES_JSON.
 *
 * Returns:
 *   The body of the test that covers the roles with the bar switched off.
 */
function offRolesTest(off, targets = [], landings = []) {
  const expect = (found) => ({ toHaveCount: async (count) => assert.equal(found.hosts, count) });
  return specBody(
    "services.menu off",
    { MENU_OFF_ROLES_JSON: off, MENU_TARGET_ROLES_JSON: targets, MENU_LANDING_ROLES_JSON: landings },
    expect,
  );
}

/**
 * Args:
 *   folded: whether the sign-in page starts with the bar folded.
 *   home: the address its home entry leads to.
 *
 * Returns:
 *   The run of the open-bar test on an onion role whose guest lands on the sign-in in clearnet.
 */
function openBarOnSignIn({ folded, home }) {
  let open = !folded;
  const page = {
    addInitScript: async () => undefined,
    goto: async () => ({ status: () => 200, headers: () => ({ "content-type": "text/html" }) }),
    url: () => `${SIGN_IN_CONSOLE}realms/main/login`,
    evaluate: async () => undefined,
    locator: (selector) => ({
      selector,
      click: async () => {
        open = true;
      },
      evaluate: async () => 40,
    }),
  };
  const visible = (selector) => (selector.endsWith(".tab") ? !open : open);
  const attributes = { "aria-label": "Platform", href: home };
  const expect = (found, message) => ({
    toBe: (value) => assert.equal(found, value, message),
    toBeAttached: async () => undefined,
    toBeGreaterThan: (value) => assert.ok(found > value, message),
    toBeVisible: async () => assert.ok(visible(found.selector), message),
    toHaveAttribute: async (name, pattern) => assert.ok(pattern.test(attributes[name]), message),
    toHaveCount: async () => undefined,
  });
  const body = specBody(
    "opened directly shows the bar",
    {
      MENU_TARGET_ROLES_JSON: [{ id: "web-app-prometheus", url: "http://prometheus.example.onion", folded: false }],
      MENU_LANDING_ROLES_JSON: [
        { id: "web-app-keycloak", url: SIGN_IN_CONSOLE, folded: true, dashboard: "https://dashboard.example.org/" },
      ],
    },
    expect,
    "http://dashboard.example.onion/",
  );
  return body({ context: { newPage: async () => page } });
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

test("the bar of a sign-in in another network does not count for the role that sent the guest there", async () => {
  await offRolesTest(CLOUD_OFF, [], SIGN_IN_WITH_BAR)({ context: fakeContext(1, SENT_TO_SIGN_IN) });
});

test("the bar of a sign-in in another network starts folded and leads to the dashboard there", async () => {
  await openBarOnSignIn({ folded: true, home: "https://dashboard.example.org/" });
});

test("an open bar on a sign-in that starts folded is a failure", async () => {
  await assert.rejects(openBarOnSignIn({ folded: false, home: "https://dashboard.example.org/" }), /starts folded/);
});

test("a home entry of that sign-in that leads to the dashboard of the first network is a failure", async () => {
  await assert.rejects(openBarOnSignIn({ folded: true, home: "http://dashboard.example.onion/" }), /home entry/);
});
