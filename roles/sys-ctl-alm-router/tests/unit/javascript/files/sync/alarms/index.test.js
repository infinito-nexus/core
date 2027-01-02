"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PublicError, SETTINGS, World } = require("./_world");

const TEXT = "CRITICAL: svc-bkp.service on host-1, 2026-01-01T00:00:00.000Z";

test("an alarm goes out once by each of its ways, and its sender hears so", async () => {
  const world = new World();
  assert.deepEqual(await world.pass(), { passed: true });
  assert.deepEqual([world.telegram.messages.length, world.matrix.messages.length], [1, 1]);
  await world.later(() => world.tryRun());
  assert.deepEqual(await world.pass(), { passed: true });
  assert.deepEqual([world.telegram.messages.length, world.matrix.messages.length], [1, 1]);
});

test("an alarm goes only the ways it names", async () => {
  const world = new World();
  assert.deepEqual(await world.pass({ ways: ["telegram"] }), { passed: true });
  assert.deepEqual([world.telegram.messages.length, world.matrix.messages.length], [1, 0]);
});

test("a message that was refused goes out later, and its sender hears that it did not", async () => {
  const world = new World();
  world.telegram.statuses.push(429);
  assert.deepEqual(await world.pass(), { passed: false });
  assert.deepEqual([(await world.plan()).map(({ key }) => key), world.matrix.messages.length], [["telegram a1"], 1]);
  await world.later(() => world.tryRun());
  assert.deepEqual(await world.plan(), []);
  assert.equal(world.matrix.messages.length, 1);
});

test("a message whose arrival is unknown never goes out twice, and its sender hears that it is not sure", async () => {
  const world = new World();
  world.telegram.statuses.push(502);
  assert.deepEqual(await world.pass({ ways: ["telegram"] }), { passed: false });
  assert.deepEqual(await world.plan(), []);
});

test("an engine that stopped while it sent does not send again", async () => {
  const world = new World();
  await world.rules.receive(world.notice({ ways: ["telegram"] }), world.context);
  const [action] = await world.plan();
  world.telegram.answer = () => new Promise(() => {});
  world.rules.apply(action, world.context);
  await new Promise(setImmediate);
  assert.deepEqual(await world.plan(), []);
});

test("only a notice with the right key counts", () => {
  const world = new World();
  assert.equal(world.rules.notice(world.notice(), SETTINGS), true);
  assert.equal(world.rules.notice(world.notice({}, "guessed"), SETTINGS), false);
});

test("an incomplete alarm and one for a way without settings are refused, so that the server sends its mail", async () => {
  const world = new World({ matrix: undefined });
  await assert.rejects(world.pass({ level: undefined }), PublicError);
  await assert.rejects(world.pass({ ways: ["matrix"] }), PublicError);
  await assert.rejects(world.pass({ ways: "telegram" }), PublicError);
  assert.deepEqual(await world.pass({ ways: ["telegram"] }), { passed: true });
});

test("an alarm is forgotten after the set days, sent or not", async () => {
  const world = new World();
  world.telegram.statuses.push(403);
  await world.pass();
  world.later(() => {}, 7 * 24 * 60);
  assert.equal((await world.plan()).length, 1);
  world.later();
  assert.deepEqual(await world.plan(), []);
  assert.deepEqual(await world.state.pairs("alarm"), []);
});

test("a way with half of its settings stops the start", () => {
  const { rules } = new World();
  rules.check(SETTINGS);
  rules.check({ ...SETTINGS, matrix: undefined });
  assert.throws(() => rules.check({ ...SETTINGS, telegram: { ...SETTINGS.telegram, to: "" } }), /telegram/);
  assert.throws(() => rules.check({ ...SETTINGS, key: "" }), PublicError);
});

test("the message names the level, the unit, the server and the time", async () => {
  const world = new World();
  await world.pass();
  assert.equal(world.telegram.messages[0].json.text, TEXT);
  assert.equal(world.matrix.messages[0].json.body, TEXT);
});
