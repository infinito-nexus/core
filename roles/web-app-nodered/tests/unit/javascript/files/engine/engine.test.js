"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { Engine } = require("../../../../../files/javascript/engine/engine");
const { PublicError } = require("../../../../../files/javascript/engine/http");
const { memoryStore } = require("./_memory");

const START = Date.parse("2026-12-29T12:00:00Z");
const settings = { interval_seconds: 60, stale_seconds: 600, dry_run: false };
const action = (key, revision = "1") => ({ key, revision, text: `change ${key}` });
const failure = (message, extra = {}) => Object.assign(new PublicError(message), extra);

function world({ plan = () => [], read = async () => ({}), apply = async () => {}, ...rules } = {}, changed = {}) {
  const clock = { time: START };
  const lines = [];
  const store = memoryStore();
  const engine = new Engine({
    store,
    retry: { maxTries: 3, baseSeconds: 10, capSeconds: 100 },
    retentionDays: 30,
    log: (line) => lines.push(line),
    now: () => new Date(clock.time),
    random: () => 1,
  });
  engine.activate("a-b", { check() {}, read, plan, apply, ...rules }, { ...settings, ...changed });
  const later = (seconds) => {
    clock.time += seconds * 1000;
  };
  return { clock, engine, later, lines, store };
}

test("a run carries out the plan and leaves its entry", async () => {
  const applied = [];
  const { engine, store } = world({ plan: () => [action("x"), action("y")], apply: async ({ key }) => applied.push(key) });
  const entry = await engine.run("a-b", "interval");
  assert.deepEqual(applied, ["x", "y"]);
  assert.deepEqual([entry.changes, entry.errors], [2, 0]);
  const [run] = await store.runs("a-b", 1);
  assert.deepEqual([run.cause, run.changes, run.errors, run.startedAt.getTime(), run.finishedAt.getTime()], ["interval", 2, 0, START, START]);
});

test("a failed item waits longer each time and is kept as failed after the last try", async () => {
  let calls = 0;
  const { engine, later, store } = world({
    plan: () => [action("x")],
    apply: async () => {
      calls += 1;
      throw failure("no");
    },
  });
  await engine.run("a-b", "interval");
  later(9);
  await engine.run("a-b", "interval");
  assert.equal(calls, 1);
  later(1);
  await engine.run("a-b", "interval");
  assert.equal(calls, 2);
  later(19);
  await engine.run("a-b", "interval");
  assert.equal(calls, 2);
  later(1);
  const last = await engine.run("a-b", "interval");
  assert.deepEqual([calls, (await store.items("a-b"))[0].state], [3, "failed"]);
  assert.deepEqual(last.unmailed.map((item) => item.key), ["x"]);
  later(100_000);
  await engine.run("a-b", "interval");
  assert.equal(calls, 3);
});

test("the pause the server asks for is kept", async () => {
  let calls = 0;
  const { engine, later } = world({
    plan: () => [action("x")],
    apply: async () => {
      calls += 1;
      throw failure("busy", { headers: { "retry-after": "500" } });
    },
  });
  await engine.run("a-b", "interval");
  later(499);
  await engine.run("a-b", "interval");
  assert.equal(calls, 1);
  later(1);
  await engine.run("a-b", "interval");
  assert.equal(calls, 2);
});

test("a refusal is not tried again until the item changes", async () => {
  let revision = "1";
  let calls = 0;
  const { engine, later, store } = world({
    plan: () => [action("x", revision)],
    apply: async () => {
      calls += 1;
      if (revision === "1") {
        throw failure("forbidden", { transient: false });
      }
    },
  });
  await engine.run("a-b", "interval");
  later(1000);
  await engine.run("a-b", "interval");
  assert.equal(calls, 1);
  revision = "2";
  await engine.run("a-b", "interval");
  assert.equal(calls, 2);
  assert.deepEqual(await store.items("a-b"), []);
});

test("one failing item stops no other, and an item that left the plan is forgotten", async () => {
  let plan = [action("x"), action("y")];
  const applied = [];
  const { engine, store } = world({
    plan: () => plan,
    apply: async ({ key }) => {
      if (key === "x") {
        throw failure("no");
      }
      applied.push(key);
    },
  });
  const entry = await engine.run("a-b", "interval");
  assert.deepEqual([applied, entry.changes, entry.errors, entry.message], [["y"], 1, 1, "no"]);
  plan = [];
  await engine.run("a-b", "interval");
  assert.deepEqual(await store.items("a-b"), []);
});

test("an application that does not answer is asked again with growing pauses and never given up", async () => {
  let calls = 0;
  const { engine, later, store } = world({
    read: async () => {
      calls += 1;
      throw failure("down");
    },
  });
  await engine.run("a-b", "interval");
  await engine.run("a-b", "interval");
  assert.equal(calls, 1);
  later(100);
  await engine.run("a-b", "interval");
  later(100);
  const third = await engine.run("a-b", "interval");
  assert.equal(third.unmailed.length, 1);
  await store.markMailed("a-b", ["read"]);
  later(100);
  const fourth = await engine.run("a-b", "interval");
  assert.deepEqual([calls, fourth.unmailed.length], [4, 0]);
});

test("a sync that stands still never pauses longer than it may be late, whatever the server asks for", async () => {
  let headers = {};
  const down = async () => {
    throw failure("down", { headers });
  };
  const { engine, later, store, clock } = world({ read: down }, { stale_seconds: 30 });
  const pause = async () => ((await store.items("a-b"))[0].nextTryAt.getTime() - clock.time) / 1000;
  const pauses = [];
  for (let tries = 0; tries < 5; tries += 1) {
    await engine.run("a-b", "interval");
    pauses.push(await pause());
    later(pauses.at(-1));
  }
  assert.deepEqual(pauses, [10, 20, 30, 30, 30]);
  headers = { "retry-after": "86400" };
  await engine.run("a-b", "interval");
  assert.equal(await pause(), 30);
});

test("a dry run changes nothing and lists what it would change", async () => {
  const { engine } = world(
    {
      plan: () => [action("x")],
      apply: async () => assert.fail("a dry run changed something"),
    },
    { dry_run: true },
  );
  const entry = await engine.run("a-b", "interval");
  assert.equal(entry.changes, 0);
  assert.deepEqual((await engine.overview())[0].report, ["change x"]);
});

test("an action can stay a dry run by itself", async () => {
  const applied = [];
  const { engine } = world({ plan: () => [{ ...action("x"), dry_run: true }, action("y")], apply: async ({ key }) => applied.push(key) });
  await engine.run("a-b", "interval");
  assert.deepEqual([applied, (await engine.overview())[0].report], [["y"], ["change x"]]);
});

test("neither an entry nor the log shows the text of a foreign error", async () => {
  const { engine, lines, store } = world({
    plan: () => [action("x")],
    apply: async () => {
      throw new SyntaxError('Unexpected token in "Dear diary"');
    },
  });
  await engine.run("a-b", "interval");
  const shown = JSON.stringify([lines, await store.runs("a-b", 1), await store.items("a-b")]);
  assert.doesNotMatch(shown, /diary/);
  assert.match(shown, /SyntaxError in the rules of the sync/);
});

test("a notice during a run leads to one more run, not to two at once", async () => {
  let open;
  let atOnce = 0;
  let reads = 0;
  const gate = new Promise((resolve) => {
    open = resolve;
  });
  const { engine } = world({
    read: async () => {
      reads += 1;
      atOnce += 1;
      assert.equal(atOnce, 1);
      await gate;
      atOnce -= 1;
      return {};
    },
  });
  const first = engine.run("a-b", "interval");
  assert.equal(await engine.run("a-b", "notice"), null);
  assert.equal(await engine.run("a-b", "notice"), null);
  open();
  await first;
  assert.equal(reads, 2);
});

test("a sync another process works on is left alone", async () => {
  const { engine, store } = world({ read: async () => assert.fail("two processes ran one sync") });
  store.exclusive = async () => ({ held: false });
  assert.equal(await engine.run("a-b", "interval"), null);
});

test("a sync that has not run for the set time is late", async () => {
  const { engine, later } = world();
  later(600);
  assert.deepEqual(await engine.stale(), []);
  later(1);
  assert.deepEqual(await engine.stale(), ["a-b"]);
  await engine.run("a-b", "interval");
  assert.deepEqual(await engine.stale(), []);
});

test("old entries are deleted after the set time", async () => {
  const { engine, later, store } = world();
  await engine.run("a-b", "interval");
  later(30 * 86_400 + 1);
  await engine.run("a-b", "interval");
  assert.equal((await store.runs("a-b", 10)).length, 1);
});

test("a notice counts only when the rules of the sync accept it", () => {
  assert.equal(world().engine.accepts("a-b", {}), false);
  assert.equal(world({ notice: () => "yes" }).engine.accepts("a-b", {}), false);
  assert.equal(world({ notice: () => true }).engine.accepts("a-b", {}), true);
  assert.throws(() => world().engine.accepts("c-d", {}), /not active/);
});

test("a sender that waits hears the result of a run that knew its notice", async () => {
  let open;
  const gate = new Promise((resolve) => {
    open = resolve;
  });
  const { engine } = world({
    receive: ({ body }, { state }) => state.savePair("asked", { left: body, right: body, known: {} }),
    read: async ({ state }) => {
      const asked = await state.pairs("asked");
      await gate;
      return asked;
    },
    plan: (asked) => asked.map(({ left }) => action(left)),
    apply: async ({ key }, { state }) => state.set(key, "done"),
    answer: async ({ body }, { state }) => ({ result: await state.get(body) }),
  });
  assert.equal(engine.answers("a-b"), true);
  assert.equal(world().engine.answers("a-b"), false);

  const under = engine.run("a-b", "interval");
  const heard = Promise.all([engine.answer("a-b", { body: "x" }), engine.answer("a-b", { body: "y" })]);
  open();
  assert.deepEqual(await heard, [{ result: "done" }, { result: "done" }]);
  await under;
  assert.deepEqual(await engine.answer("a-b", { body: "z" }), { result: "done" });
});

test("closing the old node leaves the sync the new one activated", () => {
  const { engine } = world();
  const renewed = { check() {} };
  engine.activate("a-b", renewed, settings);
  engine.deactivate("a-b", { check() {} });
  assert.deepEqual(engine.active, ["a-b"]);
  engine.deactivate("a-b", renewed);
  assert.deepEqual(engine.active, []);
});

test("what follows the last action sees how each one went", async () => {
  let seen;
  const { engine } = world({
    plan: () => [action("x"), action("y")],
    apply: async ({ key }) => {
      if (key === "y") {
        throw failure("no");
      }
    },
    settle: async (results) => {
      seen = Object.fromEntries(results);
    },
  });
  await engine.run("a-b", "interval");
  assert.deepEqual(seen, { x: "done", y: "error" });
});

test("what follows the last action hears that a mail named the failed one", async () => {
  const seen = [];
  const { engine, store } = world({
    plan: () => [action("x")],
    apply: async () => {
      throw failure("no", { transient: false, tries: 8 });
    },
    settle: async (results) => seen.push(results.get("x")),
  });
  const { unmailed } = await engine.run("a-b", "interval");
  assert.equal(unmailed[0].tries, 8);
  await engine.run("a-b", "interval");
  await store.markMailed("a-b", ["x"], new Date(START));
  await engine.run("a-b", "interval");
  assert.deepEqual(seen, ["error", "kept", "mailed"]);
});

test("what a run opened is closed again, however it ends", async () => {
  let open = 0;
  const steps = { read: failure("read"), plan: failure("plan"), settle: failure("settle"), none: null };
  for (const [name, error] of Object.entries(steps)) {
    const failing = (step) => {
      if (step === name) {
        throw error;
      }
    };
    const { engine } = world({
      read: async () => {
        open += 1;
        failing("read");
      },
      plan: () => (failing("plan"), []),
      settle: async () => failing("settle"),
      release: async () => {
        open -= 1;
      },
    });
    const entry = await engine.run("a-b", "interval");
    assert.deepEqual([open, entry.message], [0, name === "none" ? "" : name], name);
  }
});

test("an item that waits by the count of its own rules is shown and left alone", async () => {
  const nextTryAt = new Date(START + 5000);
  let seen;
  const { engine, store } = world({
    plan: () => [{ ...action("x"), waiting: { tries: 5, error: "busy", nextTryAt } }],
    apply: async () => assert.fail("the item was tried"),
    settle: async (results) => {
      seen = results.get("x");
    },
  });
  const entry = await engine.run("a-b", "interval");
  const [{ key, state, tries, error, nextTryAt: next }] = await store.items("a-b");
  assert.deepEqual([key, state, tries, error, next], ["x", "waiting", 5, "busy", nextTryAt]);
  assert.deepEqual([entry.changes, entry.errors, seen], [0, 0, "waiting"]);
});

test("an entry names whom the sync wants to tell besides the operator", async () => {
  assert.deepEqual((await world().engine.run("a-b", "interval")).recipients, []);
  assert.deepEqual((await world({}, { recipients: ["author@x"] }).engine.run("a-b", "interval")).recipients, ["author@x"]);
});
