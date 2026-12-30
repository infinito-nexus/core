"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const createRules = require("../../../../../../files/javascript/sync/atmo-timer/index");
const { Engine, PublicError } = require("../../../../../../../../tests/unit/javascript/utils/sync-engine");

const SETTINGS = {
  url: "https://rsvp.example/api/cron",
  secret: "s3cr3t",
  interval_seconds: 60,
  timeout_seconds: 120,
  stale_seconds: 900,
  dry_run: false,
};

class World extends Engine {
  constructor(settings = {}) {
    super(createRules, { settings: { ...SETTINGS, ...settings } });
    this.status = 200;
    this.takes = 0;
    this.apps = {
      "https://rsvp.example": {
        answer: () => {
          this.minutes += this.takes;
          return { status: this.status };
        },
      },
    };
  }

  static async running() {
    const world = new World();
    await world.run();
    await world.later(() => world.run(), 2);
    assert.equal(world.calls.length, 1);
    return world;
  }

  async tryRun() {
    const errors = {};
    for (const action of await this.plan()) {
      await this.rules.apply(action, this.context).catch((error) => (errors[action.key] = error));
    }
    return errors;
  }
}

test("a run posts JSON with the secret and gives the cycle its time", async () => {
  const [{ method, path, headers, json, timeoutSeconds }] = (await World.running()).calls;
  assert.deepEqual(
    { method, path, headers, json, timeoutSeconds },
    { method: "POST", path: "/api/cron", headers: { "X-Cron-Secret": "s3cr3t" }, json: {}, timeoutSeconds: 120 },
  );
});

test("a new timer waits until a cycle of the sidecar must have ended", async () => {
  const world = new World();
  assert.deepEqual(await world.plan(), []);
  assert.deepEqual(await world.later(() => world.plan()), []);
  assert.equal((await world.later(() => world.plan())).length, 1);
});

test("a timer that was away starts anew and reports no silence", async () => {
  const world = await World.running();
  assert.deepEqual(await world.later(() => world.plan(), 60), []);
  assert.deepEqual((await world.later(() => world.plan(), 2)).map(({ key }) => key), ["cycle"]);
});

test("a dry run shows the cycle and leaves no trace", async () => {
  const world = new World({ dry_run: true });
  assert.deepEqual((await world.plan()).map(({ key }) => key), ["cycle"]);
  assert.equal(await world.state.get("beat"), null);
});

test("every minute brings one cycle, and a failed one simply gives way to the next", async () => {
  const world = await World.running();
  world.status = 401;
  const { cycle } = await world.later(() => world.tryRun());
  assert.match(cycle.message, /answered 401$/);
  assert.equal(cycle.transient, true);
  world.status = 200;
  assert.deepEqual(await world.later(() => world.tryRun()), {});
  assert.deepEqual(await world.later(() => world.tryRun()), {});
  assert.equal(world.calls.length, 4);
});

test("a cycle that filled its minute is not followed at once by another", async () => {
  const world = await World.running();
  world.takes = 2;
  await world.later(() => world.run());
  assert.deepEqual(await world.plan(), []);
  assert.equal((await world.later(() => world.plan())).length, 1);
});

test("a long silence is reported as one item until a cycle succeeds", async () => {
  const world = await World.running();
  world.status = 500;
  assert.deepEqual(Object.keys(await world.later(() => world.tryRun(), 15)), ["cycle"]);
  const first = await world.later(() => world.tryRun());
  assert.equal(first.silence.message, "atmo has taken in no events since 2026-01-01T00:02:00.000Z");
  assert.equal(first.silence.transient, false);
  const revision = async () => (await world.plan()).find(({ key }) => key === "silence")?.revision;
  const reported = await world.later(revision);
  await world.tryRun();
  assert.equal(await world.later(revision), reported);
  world.status = 200;
  assert.deepEqual(await world.tryRun(), {});
  assert.equal(await world.later(revision), undefined);
});

test("missing settings stop the sync", () => {
  const { rules } = new World();
  rules.check(SETTINGS);
  for (const key of ["url", "secret", "interval_seconds", "timeout_seconds"]) {
    assert.throws(() => rules.check({ ...SETTINGS, [key]: "" }), PublicError, key);
  }
});
