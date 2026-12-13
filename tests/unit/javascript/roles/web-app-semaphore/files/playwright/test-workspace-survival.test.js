const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-semaphore/files/playwright/test-workspace-survival.js");
const APP_CONTROL = { name: "app-control", id: 1 };
const MOVED_PROJECT = 999;

/**
 * Returns:
 *   An empty platform: the environments of the app-control project, the
 *   project id of every applied workspace, what the spec removed, every
 *   apply and destroy in order, and `hang`, the step ("check" or "destroy")
 *   that never answers, as a step the test timeout ends.
 */
function platform() {
  return {
    environments: [],
    nextId: 100,
    applied: 0,
    projects: new Map(),
    moved: new Set(),
    destroyed: [],
    deleted: [],
    unstaged: [],
    events: [],
    hang: null,
  };
}

const NEVER = new Promise(() => {});

function fakeExpect(value, message) {
  const fail = (detail) => {
    throw new Error(`${message}: ${detail}`);
  };
  return {
    toHaveLength: (length) => value.length === length || fail(`holds ${value.length}`),
    toBe: (want) => Object.is(value, want) || fail(`got ${value}`),
    toEqual: (want) => JSON.stringify(value) === JSON.stringify(want) || fail(`got ${JSON.stringify(value)}`),
    toContain: (want) => value.includes(want) || fail(`lacks ${want}`),
  };
}

/**
 * Args:
 *   state: the platform the Semaphore API reads and writes.
 *
 * Returns:
 *   The shared helpers, serving the environments of the app-control project.
 */
function fakeShared(state) {
  return {
    env: { projectName: APP_CONTROL.name, userGroupPath: "/users" },
    signInAsAdministrator: async () => {},
    apiResponse: async () => ({ status: () => 204 }),
    api: async (page, method, url, body) => {
      if (url === "/users") {
        return [];
      }
      const [, id] = url.match(/^\/project\/\d+\/environment(?:\/(\d+))?$/);
      const others = state.environments.filter((environment) => String(environment.id) !== id);
      if (method === "GET") {
        return state.environments.map((environment) => ({ ...environment }));
      }
      if (method === "POST") {
        state.environments.push({ ...body, id: state.nextId++ });
      }
      if (method === "PUT") {
        state.environments = [...others, { ...body }];
      }
      if (method === "DELETE") {
        state.environments = others;
      }
      return null;
    },
  };
}

/**
 * Args:
 *   state: the platform the workspaces live on.
 *
 * Returns:
 *   The workspace fixture helpers the spec calls before and after the update.
 */
function fakeWorkspaces(state) {
  return {
    PROBE_RUN_MS: 1,
    requireWorkspaces: () => {},
    skipWithoutPlatformHost: () => {},
    workspaceFixture: () => ({ workspace: crypto.randomUUID(), applying: false, destroyed: false, giteaToken: null, repository: false, staged: [] }),
    openWorkspace: async (shared, browser, fixture) => {
      fixture.context = await browser.newContext();
      fixture.page = {};
      Object.assign(fixture, { applying: true, repository: true });
      state.applied += 1;
      state.events.push(`apply ${fixture.workspace}`);
      state.projects.set(`ws-${fixture.workspace}`, 500 + state.applied);
      fixture.result = { alias: `ws-${fixture.workspace}`, project_id: state.projects.get(`ws-${fixture.workspace}`) };
    },
    closeWorkspace: async (shared, fixture) => {
      if (state.hang === "destroy") {
        return NEVER;
      }
      if (fixture.applying && !fixture.destroyed) {
        state.destroyed.push(fixture.workspace);
        state.events.push(`destroy ${fixture.workspace}`);
      }
      state.unstaged.push(...fixture.staged);
      await fixture.context.close();
    },
    namedProject: async (shared, page, name) => {
      if (name === APP_CONTROL.name) {
        return { id: APP_CONTROL.id };
      }
      if (state.hang === "check") {
        return NEVER;
      }
      return { id: state.moved.has(name) ? MOVED_PROJECT : state.projects.get(name) };
    },
    storeVaultToken: async () => "vault",
    vaultWrite: async () => {},
    storeGiteaToken: async () => "gitea",
    markedOrganization: async () => "organization",
    keycloakAdmin: async (context, method) => (method === "GET" ? [{ name: "Owner", id: "owners" }] : null),
    withoutAdminEvents: async (context, body) => body(),
    superAdmin: () => ({ username: "admin", password: "secret", options: {} }),
    keycloakBase: () => "https://keycloak.example",
    keycloakRealm: () => "realm",
  };
}

/**
 * Args:
 *   state: the platform the spec runs against.
 *
 * Returns:
 *   The survival test body, taking `DEPLOY_IS_UPDATE` from the environment.
 */
function load(state) {
  const bodies = [];
  const fakeTest = (title, body) => bodies.push(body);
  fakeTest.describe = (title, body) => body();
  fakeTest.describe.configure = () => {};
  fakeTest.setTimeout = () => {};
  const globals = { console };
  loadInternals(
    SPEC,
    [],
    {
      "node:crypto": crypto,
      "@playwright/test": { test: fakeTest, expect: fakeExpect },
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./personas": {
        keycloakAdminAddUserToGroup: async () => true,
        keycloakAdminCreateUser: async (request, base, realm, user) => `id-${user.username}`,
        keycloakAdminDeleteUser: async (request, base, realm, id) => state.deleted.push(id),
        realmUsername: (tag) => `${tag}${state.applied}`,
        requireDotenvValue: (value) => value,
      },
      "./personas/utils/workspace": { strictFlag: (value) => value === "true" },
      "./workspace-fixture": fakeWorkspaces(state),
    },
    globals,
  );
  globals.module.exports.register(fakeShared(state));
  const browser = { newContext: async () => ({ newPage: async () => ({}), close: async () => {}, request: {} }) };
  return (update) => {
    process.env.DEPLOY_IS_UPDATE = String(update);
    return bodies[0]({ browser });
  };
}

function markers(state) {
  return state.environments.map((environment) => JSON.parse(environment.env));
}

/**
 * Args:
 *   pending: a run of the test body that a hung step keeps from settling.
 *
 * Returns:
 *   "stalled" once every step before the hung one ran, "settled" if the run
 *   ended on its own.
 */
function stalled(pending) {
  const settled = pending.then(
    () => "settled",
    () => "settled",
  );
  return Promise.race([settled, new Promise((resolve) => setTimeout(() => resolve("stalled"), 50))]);
}

test("a rerun of the first deploy tears down the plant it replaces", async () => {
  const state = platform();
  const run = load(state);
  await run(false);
  const [first] = markers(state);
  state.events.length = 0;
  await run(false);
  const [second] = markers(state);
  assert.deepEqual(state.events, [`destroy ${first.SURVIVAL_WORKSPACE}`, `apply ${second.SURVIVAL_WORKSPACE}`]);
  assert.deepEqual(state.destroyed, [first.SURVIVAL_WORKSPACE]);
  assert.deepEqual(state.deleted, [first.SURVIVAL_OWNER_ID]);
  assert.deepEqual(state.unstaged, [`ws-${first.SURVIVAL_WORKSPACE}/survival/planted`]);
  assert.deepEqual(
    markers(state).map((marker) => marker.SURVIVAL_WORKSPACE === first.SURVIVAL_WORKSPACE),
    [false],
  );
});

test("a retry of the update deploy reports the first cause and releases the plant once", async () => {
  const state = platform();
  const run = load(state);
  await run(false);
  const [planted] = markers(state);
  state.moved.add(`ws-${planted.SURVIVAL_WORKSPACE}`);
  const firstCause = /the update must keep the project ws-\S+ in place: got 999/;
  await assert.rejects(run(true), firstCause);
  await assert.rejects(run(true), (error) => /an earlier run of this update deploy/.test(error.message) && firstCause.test(error.message));
  assert.deepEqual(state.destroyed, [planted.SURVIVAL_WORKSPACE]);
  assert.deepEqual(state.deleted, [planted.SURVIVAL_OWNER_ID]);
  assert.deepEqual(
    markers(state).map((marker) => [marker.SURVIVAL_OWNER_ID, firstCause.test(marker.SURVIVAL_VERDICT)]),
    [[undefined, true]],
  );
});

test("a retry after a teardown the timeout ended reports the cause the check found", async () => {
  const state = platform();
  const run = load(state);
  await run(false);
  const [planted] = markers(state);
  const alias = `ws-${planted.SURVIVAL_WORKSPACE}`;
  state.moved.add(alias);
  state.hang = "destroy";
  assert.equal(await stalled(run(true)), "stalled");
  state.hang = null;
  state.moved.delete(alias);
  state.projects.delete(alias);
  const firstCause = /the update must keep the project ws-\S+ in place: got 999/;
  await assert.rejects(run(true), (error) => /an earlier run of this update deploy/.test(error.message) && firstCause.test(error.message));
  assert.deepEqual(state.destroyed, [planted.SURVIVAL_WORKSPACE]);
  assert.deepEqual(
    markers(state).map((marker) => [marker.SURVIVAL_OWNER_ID, firstCause.test(marker.SURVIVAL_VERDICT)]),
    [[undefined, true]],
  );
});

test("a retry after a check the timeout ended reports it and releases the plant", async () => {
  const state = platform();
  const run = load(state);
  await run(false);
  const [planted] = markers(state);
  state.hang = "check";
  assert.equal(await stalled(run(true)), "stalled");
  state.hang = null;
  const unfinished = /an earlier run of this update deploy checked ws-\S+ and failed: the check of ws-\S+ did not finish/;
  await assert.rejects(run(true), unfinished);
  assert.deepEqual(state.destroyed, [planted.SURVIVAL_WORKSPACE]);
  assert.deepEqual(
    markers(state).map((marker) => [marker.SURVIVAL_OWNER_ID, /did not finish/.test(marker.SURVIVAL_VERDICT)]),
    [[undefined, true]],
  );
});
