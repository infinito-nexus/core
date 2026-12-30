const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { plantedCopy } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/plant.js"));
const { SHARED, loadShared } = require("./shared-internals");

const FORCE_GUARD = 'if (task.status === "stopping" && !task.start) {';
const UNFINISHED_THROW = "throw new Error(`task ${taskId}";
const SETTLE_ALL = "const settled = await Promise.allSettled(stops.map(async (stop) => stop()));";
const SEQUENTIAL_STOPS = "for (const stop of stops) { await stop(); } const settled = [];";
const ATTACH_GUARD = "if (failed && problems.length > 0) {";
const STARTED = "2026-12-14T00:52:27Z";
const STILL_STOPPING = /task 19 of project 7 is still stopping after its stop/;

/**
 * Args:
 *   file: the helper module to load.
 *   fields: the task's own fields; `{}` for a task no runner ever ran, which
 *     carries no `start` key, as Semaphore v2.20.24 omits it.
 *   options: `forcedEnds`, whether a forced stop ends the task (default true),
 *     and `plainEnds`, whether a stop without force ends it (default false).
 *
 * Returns:
 *   `run`, which stops the task, `stops`, the `force` of every stop sent,
 *   `task`, `elapsed`, the fake milliseconds spent, and `STOP_WORST_MS`.
 */
function load(file, fields, { forcedEnds = true, plainEnds = false } = {}) {
  let clock = 0;
  const globals = { console, Date: { now: () => clock } };
  const { stopUnfinishedTask, STOP_WORST_MS } = loadShared(file, ["stopUnfinishedTask", "STOP_WORST_MS"], globals);
  const task = { id: 19, status: "starting", ...fields };
  const stops = [];
  globals.pause = async (ms) => {
    clock += ms;
  };
  globals.api = async (page, method, route, data) => {
    if (method === "POST") {
      stops.push(data.force);
      task.status = (data.force ? forcedEnds : plainEnds) ? "stopped" : "stopping";
    }
    return { ...task };
  };
  return { run: () => stopUnfinishedTask({}, 7, task.id), stops, task, elapsed: () => clock, STOP_WORST_MS };
}

/**
 * Args:
 *   file: the helper module to load.
 *
 * Returns:
 *   `withStops` of the module.
 */
function loadWithStops(file) {
  return loadShared(file, ["withStops"], { console, AggregateError, Promise }).withStops;
}

/**
 * Args:
 *   withStops: the helper under test.
 *
 * Returns:
 *   What `withStops` settled with when the body and both stops throw, and
 *   `ran`, the stops that ran, in order.
 */
async function failingBodyAndStops(withStops) {
  const ran = [];
  const body = new Error("the body failed\nwith its detail");
  const first = new Error("the first stop failed");
  const second = new Error("the second stop failed");
  const outcome = await withStops(
    async () => {
      throw body;
    },
    [
      async () => {
        ran.push("first");
        throw first;
      },
      async () => {
        ran.push("second");
        throw second;
      },
    ],
  ).catch((error) => error);
  return { outcome, ran, body, first, second };
}

test("a task no runner ever ran gets a forced stop after the grace", async () => {
  const { run, stops, task } = load(SHARED, {});
  await run();
  assert.deepEqual(stops, [false, true]);
  assert.equal(task.status, "stopped");
});

test("a task whose start is an explicit null counts as never started and gets a forced stop", async () => {
  const { run, stops, task } = load(SHARED, { start: null });
  await run();
  assert.deepEqual(stops, [false, true]);
  assert.equal(task.status, "stopped");
});

test("a task that ends on its stop is neither forced nor reported", async () => {
  const { run, stops } = load(SHARED, { start: STARTED }, { plainEnds: true });
  await run();
  assert.deepEqual(stops, [false]);
});

test("a task that started is never forced and fails naming its id and status", async () => {
  const { run, stops } = load(SHARED, { start: STARTED });
  await assert.rejects(run(), STILL_STOPPING);
  assert.deepEqual(stops, [false]);
});

test("a forced task still unfinished fails within the worst case", async () => {
  const { run, stops, elapsed, STOP_WORST_MS } = load(SHARED, {}, { forcedEnds: false });
  await assert.rejects(run(), STILL_STOPPING);
  assert.deepEqual(stops, [false, true]);
  assert.ok(elapsed() <= STOP_WORST_MS, `${elapsed()} ms must stay within ${STOP_WORST_MS} ms`);
});

test("negative control: without the forced stop the never-started task blocks", async () => {
  const { run, stops } = load(plantedCopy(SHARED, FORCE_GUARD, "if (false) {"), {});
  await assert.rejects(run(), STILL_STOPPING);
  assert.deepEqual(stops, [false]);
});

test("negative control: a check blind to start forces a started task", async () => {
  const { run, stops } = load(plantedCopy(SHARED, FORCE_GUARD, 'if (task.status === "stopping") {'), { start: STARTED });
  await run();
  assert.deepEqual(stops, [false, true]);
});

test("negative control: a check for a missing start key leaves an explicit null start blocking", async () => {
  const planted = plantedCopy(SHARED, FORCE_GUARD, 'if (task.status === "stopping" && task.start === undefined) {');
  const { run, stops } = load(planted, { start: null });
  await assert.rejects(run(), STILL_STOPPING);
  assert.deepEqual(stops, [false]);
});

test("negative control: without the throw a stuck task passes silently", async () => {
  const { run } = load(plantedCopy(SHARED, UNFINISHED_THROW, "return (`task ${taskId}"), { start: STARTED });
  await run();
});

test("withStops returns the body's value once every stop ran", async () => {
  const ran = [];
  const value = await loadWithStops(SHARED)(async () => "value", [async () => ran.push("stop")]);
  assert.equal(value, "value");
  assert.deepEqual(ran, ["stop"]);
});

test("withStops rethrows a failed body's own error when every stop passed", async () => {
  const body = new Error("the body failed");
  const outcome = await loadWithStops(SHARED)(async () => {
    throw body;
  }, [async () => {}]).catch((error) => error);
  assert.equal(outcome, body);
});

test("withStops keeps a failed body's error primary and attaches every failed stop", async () => {
  const { outcome, ran, body, first, second } = await failingBodyAndStops(loadWithStops(SHARED));
  assert.deepEqual(ran, ["first", "second"]);
  assert.ok(outcome instanceof AggregateError, `${outcome} must be an AggregateError`);
  assert.equal(outcome.cause, body);
  assert.deepEqual(outcome.errors, [body, first, second]);
  assert.ok(outcome.message.startsWith(body.message), outcome.message);
});

test("withStops runs every stop when the first throws and throws them together", async () => {
  const ran = [];
  const first = new Error("the first stop failed");
  const second = new Error("the second stop failed");
  const outcome = await loadWithStops(SHARED)(async () => "value", [
    async () => {
      ran.push("first");
      throw first;
    },
    () => {
      ran.push("second");
      throw second;
    },
    async () => ran.push("third"),
  ]).catch((error) => error);
  assert.deepEqual(ran, ["first", "second", "third"]);
  assert.ok(outcome instanceof AggregateError, `${outcome} must be an AggregateError`);
  assert.deepEqual(outcome.errors, [first, second]);
});

test("negative control: stops run one after another in a finally mask the body's error and skip the rest", async () => {
  const { outcome, ran, first } = await failingBodyAndStops(loadWithStops(plantedCopy(SHARED, SETTLE_ALL, SEQUENTIAL_STOPS)));
  assert.equal(outcome, first);
  assert.deepEqual(ran, ["first"]);
});

test("negative control: without the attachment the failed stops are lost", async () => {
  const { outcome, body } = await failingBodyAndStops(loadWithStops(plantedCopy(SHARED, ATTACH_GUARD, "if (false) {")));
  assert.equal(outcome, body);
});
