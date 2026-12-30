const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/e2e/playwright/test-workspace-survival.js");
const APP_CONTROL = { name: "app-control", id: 1 };
const MOVED_PROJECT = 999;
const RUNNER_TAG = "export-runner";
const LINK = "https://store.example/export.tar";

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
    failTeardown: false,
    secret: null,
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
    beforeEach: async () => {},
    signInViaOidc: async () => {},
    logout: async () => {},
    apiResponse: async () => ({ status: () => 204 }),
    api: async (page, method, url, body) => {
      if (url === "/users") {
        return [];
      }
      if (url === "/runners") {
        return [{ tags: [RUNNER_TAG], active: true }];
      }
      if (url === "/projects") {
        return [...state.projects.values()].map((id) => ({ id }));
      }
      if (/\/schedules$/.test(url)) {
        return [{ template_id: 1, active: true, cron_format: "5 4 * * 1" }];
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
      if (state.hang === "open") {
        return NEVER;
      }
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
      if (state.failTeardown) {
        throw new Error("the teardown of the workspace failed");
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
    vaultWrite: async (context, token, mount, path, fields) => {
      state.secret = fields.value;
      if (state.hang === "plant") {
        return NEVER;
      }
    },
    namedTemplate: async () => ({ id: 1 }),
    runProbe: async (shared, fixture, projectId, script, args) => ({ nonce: args[0] }),
    probeLines: (run) => [run.nonce],
    expectSucceeded: () => {},
    runTemplate: async () => ({ lines: [LINK] }),
    lastLine: (lines) => lines[lines.length - 1],
    http: async () => ({ body: async () => Buffer.alloc(0) }),
    expectStatus: async () => {},
    readTar: () => [{ name: "passphrase.age", data: Buffer.alloc(0) }, { name: "secrets.kdbx", data: Buffer.alloc(0) }],
    ageIdentity: () => ({ privateKey: "key" }),
    ageDecrypt: () => Buffer.from("passphrase"),
    readKdbx: () => [{ Title: "survival/planted#value", Password: state.secret }],
    registerRecipient: async () => {},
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
        requireDotenvValue: (value) => value ?? RUNNER_TAG,
      },
      "./personas/utils/workspace": { strictFlag: (value) => value === "true" },
      "./workspace-fixture": fakeWorkspaces(state),
    },
    globals,
  );
  globals.module.exports.register(fakeShared(state));
  const browser = { newContext: async () => ({ newPage: async () => ({}), close: async () => {}, request: {} }) };
  return (update) => {
    const previous = process.env.DEPLOY_IS_UPDATE;
    process.env.DEPLOY_IS_UPDATE = String(update);
    try {
      return bodies[0]({ browser });
    } finally {
      if (previous === undefined) {
        delete process.env.DEPLOY_IS_UPDATE;
      } else {
        process.env.DEPLOY_IS_UPDATE = previous;
      }
    }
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

test("a plant the timeout cut off is swept by the rerun and never planted twice", async () => {
  const state = platform();
  const run = load(state);
  state.hang = "plant";
  assert.equal(await stalled(run(false)), "stalled");
  const [partial] = markers(state);
  state.hang = null;
  await run(false);
  assert.deepEqual(state.destroyed, [partial.SURVIVAL_WORKSPACE]);
  assert.deepEqual(
    markers(state).map((marker) => [marker.SURVIVAL_WORKSPACE === partial.SURVIVAL_WORKSPACE, marker.SURVIVAL_PLANTING]),
    [[false, undefined]],
  );
});

test("a plant cut off before the apply is swept without a destroy and never planted twice", async () => {
  const state = platform();
  const run = load(state);
  state.hang = "open";
  assert.equal(await stalled(run(false)), "stalled");
  const [partial] = markers(state);
  state.hang = null;
  await run(false);
  assert.deepEqual(state.destroyed, []);
  assert.deepEqual(state.unstaged, [`ws-${partial.SURVIVAL_WORKSPACE}/survival/planted`]);
  assert.deepEqual(
    markers(state).map((marker) => [marker.SURVIVAL_WORKSPACE === partial.SURVIVAL_WORKSPACE, marker.SURVIVAL_PLANTING]),
    [[false, undefined]],
  );
});

test("the update deploy never verifies a plant that did not finish and releases it", async () => {
  const state = platform();
  const run = load(state);
  state.hang = "plant";
  assert.equal(await stalled(run(false)), "stalled");
  const [partial] = markers(state);
  state.hang = null;
  await assert.rejects(run(true), /did not finish planting ws-\S+, so there is nothing to check/);
  assert.deepEqual(state.destroyed, [partial.SURVIVAL_WORKSPACE]);
  assert.deepEqual(markers(state), []);
});

test("a teardown failure after a passed survival check does not poison the retry", async () => {
  const state = platform();
  const run = load(state);
  await run(false);
  const [planted] = markers(state);
  state.failTeardown = true;
  await assert.rejects(run(true), /the teardown of the workspace failed/);
  assert.deepEqual(
    markers(state).map((marker) => [marker.SURVIVAL_OWNER_ID, marker.SURVIVAL_VERDICT]),
    [[planted.SURVIVAL_OWNER_ID, ""]],
  );
  state.failTeardown = false;
  await run(true);
  assert.deepEqual(state.destroyed, [planted.SURVIVAL_WORKSPACE]);
  assert.deepEqual(
    markers(state).map((marker) => [marker.SURVIVAL_OWNER_ID, marker.SURVIVAL_VERDICT]),
    [[undefined, ""]],
  );
});

test("the helper leaves DEPLOY_IS_UPDATE as it found it", async () => {
  const before = process.env.DEPLOY_IS_UPDATE;
  try {
    for (const previous of [undefined, "sentinel"]) {
      if (previous === undefined) {
        delete process.env.DEPLOY_IS_UPDATE;
      } else {
        process.env.DEPLOY_IS_UPDATE = previous;
      }
      await load(platform())(false);
      assert.equal(process.env.DEPLOY_IS_UPDATE, previous);
    }
  } finally {
    if (before === undefined) {
      delete process.env.DEPLOY_IS_UPDATE;
    } else {
      process.env.DEPLOY_IS_UPDATE = before;
    }
  }
});
