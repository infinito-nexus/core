const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const { plantedCopy } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/plant.js"));
const { SHARED, loadShared } = require("./shared-internals");

const FIXTURE = path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/e2e/playwright/workspace-fixture.js");
const SEMAPHORE_PATH = "store/semaphore";
const GITEA_PATH = "store/gitea";
const FINISHED = new Set(["success", "error", "stopped", "rejected"]);
const ACTIVE_FILTER = "const active = tasks.filter((task) => !TASK_FINISHED.has(task.status));";
const STORE_REVOKE = '() => revokeSelf(context, token, "the store AppRole token")';
const STORE_WITH_STOPS = 'return withStops(() => use(token), [() => revokeSelf(context, token, "the store AppRole token")]);';
const STORE_FINALLY = 'try { return await use(token); } finally { await revokeSelf(context, token, "the store AppRole token"); }';
const SHARED_MODULE = loadShared(SHARED, ["withStops"], { console, AggregateError, Promise });

function fakeExpect(actual, message) {
  return {
    toBe(expected) {
      assert.equal(actual, expected, message);
    },
  };
}

function settle() {
  return new Promise((resolve) => setImmediate(resolve));
}

/**
 * Args:
 *   file: the fixture module to load.
 *   vault: the store entries by path below the platform mount; a rotation
 *     writes `store/gitea` first and `store/semaphore` once it finishes, as
 *     `rotate_store_credentials.py` does.
 *   tasks: the tasks of `rotate store credentials` Semaphore lists.
 *   revokeFailure: the error every revocation throws, none when omitted.
 *
 * Returns:
 *   `semaphore`, which calls `storeSemaphoreToken` of the module,
 *   `withStoreToken`, which calls `withStoreVaultToken` of the module with its
 *   `use`, `rotations`, the runs it started, `awaited`, the ids of the foreign
 *   runs it waited for, `issued` and `revoked`, the store AppRole tokens,
 *   `started`, which resolves once a run began, and `finish`, which ends every
 *   run begun.
 */
function load(file, vault, tasks = [], revokeFailure = null) {
  const globals = { Buffer, URL, console, process, setImmediate };
  const { storeSemaphoreToken, withStoreVaultToken } = loadInternals(
    file,
    ["storeSemaphoreToken", "withStoreVaultToken"],
    {
      "@playwright/test": { test: () => {}, expect: fakeExpect },
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./_shared": SHARED_MODULE,
      "./personas/utils/workspace": new Proxy({ TASK_FINISHED: FINISHED }, { get: (stubs, name) => stubs[name] ?? (() => undefined) }),
    },
    globals,
  );
  const state = { rotations: [], awaited: [], issued: [], revoked: [] };
  let begun;
  let release;
  const started = new Promise((resolve) => {
    begun = resolve;
  });
  const finished = new Promise((resolve) => {
    release = resolve;
  });
  globals.storeVaultToken = async () => {
    const token = `store-approle-${state.issued.length}`;
    state.issued.push(token);
    return token;
  };
  globals.revokeSelf = async (context, token) => {
    state.revoked.push(token);
    if (revokeFailure) {
      throw revokeFailure;
    }
  };
  globals.vaultRead = async (context, token, mount, entry) => {
    assert.ok(!state.revoked.includes(token), `the read of ${entry} must use a live token`);
    return entry in vault ? vault[entry] : null;
  };
  globals.workspacesProjectName = () => "Workspaces";
  globals.namedProject = async () => ({ id: 7 });
  globals.namedTemplate = async (shared, page, projectId, name) => ({ id: 9, projectId, name });
  globals.expectSucceeded = (run) => assert.equal(run.status, "success");
  globals.runTemplate = async (shared, page, projectId, templateId) => {
    const task = { id: 100 + tasks.length, status: "running" };
    tasks.push(task);
    state.rotations.push([projectId, templateId]);
    vault[GITEA_PATH] = { token: "rotated-gitea", expires_at: "2026-12-28T00:00:00+00:00" };
    begun();
    await finished;
    vault[SEMAPHORE_PATH] = { token: "rotated", expires_at: "2026-12-28T00:00:00+00:00" };
    task.status = "success";
    return { status: "success" };
  };
  globals.awaitTask = async (shared, page, projectId, taskId) => {
    state.awaited.push(taskId);
    while (!FINISHED.has(tasks.find((task) => task.id === taskId).status)) {
      await settle();
    }
  };
  const shared = {
    api: async (page, method, route) => {
      assert.equal(`${method} ${route}`, "GET /project/7/templates/9/tasks");
      return tasks.map((task) => ({ ...task }));
    },
  };
  return {
    semaphore: () => storeSemaphoreToken(shared, {}, {}, "spec"),
    withStoreToken: (use) => withStoreVaultToken({}, use),
    started,
    finish: release,
    ...state,
  };
}

function planted(old, replacement) {
  return plantedCopy(FIXTURE, old, replacement);
}

/**
 * Args:
 *   file: the fixture module to load.
 *
 * Returns:
 *   What `withStoreVaultToken` settled with when its `use` and the revocation
 *   both throw, the two errors, and the store AppRole tokens revoked.
 */
async function failingUseAndRevoke(file) {
  const revoke = new Error("the revocation of the store AppRole token answered 403");
  const read = new Error("OpenBao must hold platform/store/semaphore");
  const fake = load(file, {}, [], revoke);
  const outcome = await fake
    .withStoreToken(async () => {
      throw read;
    })
    .catch((error) => error);
  return { outcome, read, revoke, revoked: fake.revoked };
}

/**
 * Args:
 *   file: the fixture module to load.
 *
 * Returns:
 *   The state of `load` after two specs read the store's tokens on a fresh
 *   deploy, the second while the rotation of the first still runs and has
 *   written the Gitea entry but not yet the Semaphore entry.
 */
async function concurrentReads(file) {
  const fake = load(file, {});
  const first = fake.semaphore();
  await fake.started;
  const second = fake.semaphore();
  await new Promise((resolve) => setTimeout(resolve, 20));
  fake.finish();
  assert.deepEqual(await Promise.all([first, second]), ["rotated", "rotated"]);
  return fake;
}

test("a store whose rotation never ran gets its Semaphore token from one rotation run first", async () => {
  const fake = load(FIXTURE, {});
  fake.finish();
  assert.equal(await fake.semaphore(), "rotated");
  assert.deepEqual(fake.rotations, [[7, 9]]);
});

test("a stored Semaphore token is returned without a rotation run", async () => {
  const fake = load(FIXTURE, { [SEMAPHORE_PATH]: { token: "stored", expires_at: "2026-12-28T00:00:00+00:00" } });
  assert.equal(await fake.semaphore(), "stored");
  assert.deepEqual(fake.rotations, []);
});

test("a finished rotation task starts no wait and does not hold back the run", async () => {
  const fake = load(FIXTURE, {}, [{ id: 3, status: "success" }]);
  fake.finish();
  assert.equal(await fake.semaphore(), "rotated");
  assert.deepEqual(fake.rotations, [[7, 9]]);
  assert.deepEqual(fake.awaited, []);
});

test("a spec reading while another spec's rotation runs waits for it and starts none", async () => {
  const fake = await concurrentReads(FIXTURE);
  assert.deepEqual(fake.rotations, [[7, 9]]);
  assert.deepEqual(fake.awaited, [100]);
});

test("every store AppRole token the reads log in with is revoked", async () => {
  const fake = await concurrentReads(FIXTURE);
  assert.equal(fake.issued.length, 4);
  assert.deepEqual([...fake.revoked].sort(), [...fake.issued].sort());
});

test("negative control: a seed blind to running rotations starts a second one", async () => {
  const fake = await concurrentReads(planted(ACTIVE_FILTER, "const active = [];"));
  assert.deepEqual(fake.rotations, [
    [7, 9],
    [7, 9],
  ]);
  assert.deepEqual(fake.awaited, []);
});

test("negative control: a read without the revocation leaves the store AppRole tokens alive", async () => {
  const fake = await concurrentReads(planted(STORE_REVOKE, "() => undefined"));
  assert.deepEqual(fake.revoked, []);
});

test("a failed read with the store token stays the primary error when its revocation fails too", async () => {
  const { outcome, read, revoke, revoked } = await failingUseAndRevoke(FIXTURE);
  assert.deepEqual(revoked, ["store-approle-0"]);
  assert.ok(outcome instanceof AggregateError, `${outcome} must be an AggregateError`);
  assert.equal(outcome.cause, read);
  assert.deepEqual(outcome.errors, [read, revoke]);
});

test("a failed revocation after a passing read still fails the call", async () => {
  const revoke = new Error("the revocation of the store AppRole token answered 403");
  const fake = load(FIXTURE, {}, [], revoke);
  const outcome = await fake.withStoreToken(async () => "read").catch((error) => error);
  assert.ok(outcome instanceof AggregateError, `${outcome} must be an AggregateError`);
  assert.deepEqual(outcome.errors, [revoke]);
});

test("negative control: a revocation in a finally masks the failed read", async () => {
  const { outcome, revoke } = await failingUseAndRevoke(planted(STORE_WITH_STOPS, STORE_FINALLY));
  assert.equal(outcome, revoke);
});

test("negative control: a read that never seeds the rotation fails on a fresh deploy", async () => {
  const fake = load(planted("if (stored === null) {", "if (false) {"), {});
  await assert.rejects(fake.semaphore(), /OpenBao must hold the store's Semaphore token at platform\/store\/semaphore/);
  assert.deepEqual(fake.rotations, []);
});

const ANSI = new RegExp(`${String.fromCharCode(27)}\\[[0-9;]*[A-Za-z]`, "g");
const DESTROY_STDERR = "stderr: 'Error: Only empty projects can be removed.'";
const FIRST_LINE_SUMMARY = 'problems.map((problem) => String(problem && problem.message).split("\\n")[0]).join("; ")';

/**
 * Args:
 *   file: the fixture module to load.
 *   closeMessage: the message the close of the workspace fails with.
 *
 * Returns:
 *   `warned`, what `withWorkspace` warned after its failing body, and
 *   `outcome`, what it threw.
 */
async function failingBodyAndClose(file, closeMessage) {
  const warned = [];
  const globals = { Buffer, URL, process, console: { warn: (text) => warned.push(text) } };
  const { withWorkspace } = loadInternals(
    file,
    ["withWorkspace"],
    {
      "@playwright/test": { test: () => {}, expect: fakeExpect },
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./_shared": SHARED_MODULE,
      "./personas/utils/workspace": {
        TASK_FINISHED: FINISHED,
        ANSI,
        WORKSPACE_RUN_MS: 0,
        WORKSPACE_TEMPLATE: "",
        settledOutput: () => undefined,
        strictFlag: () => undefined,
      },
    },
    globals,
  );
  globals.openWorkspace = async () => {};
  globals.closeWorkspace = async () => {
    throw new Error(closeMessage);
  };
  const outcome = await withWorkspace(null, null, "provision", "", async () => {
    throw new Error("provision of PW-1 failed");
  }).catch((error) => error);
  return { warned, outcome };
}

/**
 * Args:
 *   tail: the output lines of the failed destroy task.
 *
 * Returns:
 *   The message a failed destroy closes a workspace with.
 */
function destroyFailure(tail) {
  return `provision: the cleanup of ws-a failed: workspace destroy of ws-a: task 68 ended error; output tail:\n${tail.join("\n")}`;
}

test("the warning after a failed body carries the output tail of the failed destroy", async () => {
  const { warned, outcome } = await failingBodyAndClose(FIXTURE, destroyFailure(["fatal: [platform]: FAILED! =>", `    ${DESTROY_STDERR}`]));
  assert.equal(outcome.message, "provision of PW-1 failed");
  assert.equal(warned.length, 1);
  assert.match(warned[0], /task 68 ended error/);
  assert.ok(warned[0].includes(DESTROY_STDERR), warned[0]);
});

test("the warning keeps the first and the last lines of a long failure, without colour or presigned signatures", async () => {
  const tail = Array.from({ length: 500 }, (_, index) => `\u001b[31mline ${index}\u001b[0m`);
  tail.push("GET /bucket/key?X-Amz-Signature=0123abcd", DESTROY_STDERR);
  const { warned } = await failingBodyAndClose(FIXTURE, destroyFailure(tail));
  const lines = warned[0].split("\n");
  assert.ok(lines.length < 100, `${lines.length} lines must stay bounded`);
  assert.match(lines[0], /task 68 ended error/);
  assert.equal(lines.at(-1), DESTROY_STDERR);
  assert.ok(!warned[0].includes("line 0\n"), "the middle of the output must be dropped");
  assert.ok(!warned[0].includes("\u001b["), "the warning must carry no colour codes");
  assert.ok(warned[0].includes("X-Amz-Signature=<blanked>"), "the presigned signature must be blanked");
});

test("negative control: a first-line summary drops the output tail of the failed destroy", async () => {
  const { warned } = await failingBodyAndClose(
    planted("cleanupSummary(problems);", `${FIRST_LINE_SUMMARY};`),
    destroyFailure(["fatal: [platform]: FAILED! =>", `    ${DESTROY_STDERR}`]),
  );
  assert.ok(!warned[0].includes(DESTROY_STDERR));
});
