"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { NOTICE, QUESTIONS, open, world } = require("./_world");

const QUESTION = { topic: "Broken lamp", mail: "dora@example.org", "Tell us more": "It went dark" };
const DAY = 24 * 60;

const problems = async (engine) => (await engine.plan()).filter(({ problem }) => problem).map(({ problem }) => problem);
const titles = ({ desk }) => desk.tickets.map(({ title }) => title);

test("an answer goes over once, with every question of the table", async () => {
  const { engine, form } = await open("zammad");
  engine.cloud.submit(form, QUESTION);
  await engine.settle();

  assert.deepEqual(titles(engine), ["Broken lamp"]);
  const { body, subject } = engine.desk.tickets[0].article;
  assert.equal(subject, "Answer 1 of form hash1");
  assert.match(body, /^What is it about\?\nBroken lamp\n\nYour mail address\ndora@example\.org\n\nTell us more\nIt went dark\n/);
  assert.match(body, /https:\/\/cloud\.example\/apps\/forms\/hash1\/results$/);

  engine.later(() => {}, DAY);
  assert.equal(await engine.run(), 0);
});

test("an answer from before the form said where it goes stays in Nextcloud", async () => {
  const engine = world("zammad");
  const form = engine.cloud.form({ questions: QUESTIONS });
  engine.cloud.submit(form, QUESTION);
  engine.later();
  assert.deepEqual(await problems(engine), ['The form "Ask us" does not say in its description where the answers go']);

  form.description = NOTICE;
  await engine.run();
  engine.later(() => engine.cloud.submit(form, { ...QUESTION, topic: "Second" }));
  await engine.settle();
  assert.deepEqual(titles(engine), ["Second"]);
});

test("answers given while the notice was gone stay in Nextcloud", async () => {
  const { engine, form } = await open("zammad");
  const { description } = form;
  form.description = "";
  await problems(engine);
  engine.later(() => engine.cloud.submit(form, QUESTION));
  engine.later(() => Object.assign(form, { description }));
  await engine.settle();
  engine.later(() => engine.cloud.submit(form, { ...QUESTION, topic: "After" }));
  await engine.settle();
  assert.deepEqual(titles(engine), ["After"]);
});

for (const [words, hidden, passed] of [
  ["was not shared stay in Nextcloud", { shared: false }, ["Before", "After"]],
  ["had another title wait while it still says where they go", { title: "Ask us!", description: NOTICE }, ["Before", "Meanwhile", "After"]],
  ["had another title stay in Nextcloud when it does not say where they go", { title: "Ask us!", description: "" }, ["Before", "After"]],
]) {
  test(`answers given while the form ${words}`, async () => {
    const { engine, form } = await open("zammad");
    const { title, description, shared } = form;
    const answer = (topic) => engine.later(() => engine.cloud.submit(form, { ...QUESTION, topic }));
    answer("Before");
    await engine.settle();
    Object.assign(form, hidden);
    assert.deepEqual(await problems(engine), ['The form "Ask us" of anna is not shared with the account of the sync']);
    answer("Meanwhile");
    engine.later(() => Object.assign(form, { title, description, shared }));
    await engine.settle();
    answer("After");
    await engine.settle();
    assert.deepEqual(titles(engine), passed);
  });
}

test("a form of the same title that belongs to somebody else is not read", async () => {
  const engine = world("zammad");
  engine.cloud.form({ ownerId: "mallory", description: NOTICE });
  assert.deepEqual(await problems(engine), ['The form "Ask us" of anna is not shared with the account of the sync']);

  const { engine: running, form } = await open("zammad");
  running.cloud.form({ ownerId: "mallory", description: NOTICE });
  running.calls.length = 0;
  running.cloud.submit(form, QUESTION);
  await running.settle();
  assert.deepEqual(titles(running), ["Broken lamp"]);
  assert.ok(running.calls.every(({ path }) => !path.endsWith("/forms/2")));
});

test("a new form of the same owner and title begins anew", async () => {
  const { engine, form } = await open("zammad");
  const next = engine.cloud.form({ description: NOTICE, questions: form.questions, shared: false });
  engine.cloud.submit(next, { ...QUESTION, topic: "Too early" });
  engine.later(() => Object.assign(form, { shared: false }));
  next.shared = true;
  await engine.settle();
  engine.later(() => engine.cloud.submit(next, { ...QUESTION, topic: "In time" }));
  await engine.settle();
  assert.deepEqual(titles(engine), ["In time"]);
});

test("a question that is gone or stands twice stops the form, and its answers wait", async () => {
  const { engine, form } = await open("zammad");
  engine.cloud.submit(form, QUESTION);
  const [topic] = form.questions;
  topic.name = "";
  topic.text = "Subject";
  assert.deepEqual(await problems(engine), ['The form "Ask us" has no question "topic"']);
  form.questions.push({ id: 9, name: "topic", text: "One" }, { id: 10, name: "topic", text: "Two" });
  assert.deepEqual(await problems(engine), ['The form "Ask us" has more than one question "topic"']);

  form.questions.length = 3;
  topic.name = "topic";
  engine.later(() => {}, DAY);
  await engine.settle();
  assert.deepEqual(titles(engine), ["Broken lamp"]);
});

test("a flood is held back, the oldest answers go first and a person can delete junk", async () => {
  const { engine, form } = await open("zammad");
  ["1", "2", "3", "4", "5"].forEach((topic) => engine.later(() => engine.cloud.submit(form, { ...QUESTION, topic })));
  const plan = await engine.plan();
  assert.equal(plan.length, 4);
  assert.match(plan[3].problem, /more than 3 answers today/);
  await assert.rejects(engine.run(), (error) => error.transient === false);
  assert.deepEqual(titles(engine), ["1", "2", "3"]);

  engine.later();
  const [flood, ...others] = await engine.plan();
  assert.deepEqual([flood.revision, others], ["2026-01-01", []]);

  form.submissions.splice(3, 1);
  engine.later(() => {}, DAY);
  await engine.settle();
  assert.deepEqual(titles(engine), ["1", "2", "3", "5"]);
});

test("more answers than one run can read stop the form", async () => {
  const { engine, form } = await open("zammad");
  Array.from({ length: 2030 }, () => engine.cloud.submit(form, QUESTION));
  assert.deepEqual(await problems(engine), ['The form "Ask us" got so many answers that none is carried over. Delete the junk in Nextcloud']);
  assert.equal(engine.writes, 0);
});

test("an answer that does not go over holds the next run at its time", async () => {
  const { engine, form } = await open("zammad");
  const stuck = engine.cloud.submit(form, { ...QUESTION, topic: "Stuck" });
  engine.later(() => engine.cloud.submit(form, QUESTION), 2);
  const actions = await engine.plan();
  await engine.rules.apply(actions[1], engine.context);
  await engine.rules.settle(new Map([[actions[0].key, "kept"], [actions[1].key, "done"]]), engine.context);
  engine.later(() => {}, 5 * DAY);
  assert.deepEqual((await engine.plan()).map(({ id }) => id), [stuck.id]);

  const { from } = await engine.state.get("form anna/Ask us");
  assert.ok(from <= stuck.timestamp);
});

test("a write that was not noted down is found and not repeated", async () => {
  const { engine, form } = await open("zammad");
  engine.cloud.submit(form, QUESTION);
  const { savePair } = engine.state;
  engine.state.savePair = async () => {
    throw new Error("the database is gone");
  };
  await assert.rejects(engine.run(), /database is gone/);
  engine.state.savePair = savePair;
  await engine.settle();
  assert.deepEqual(titles(engine), ["Broken lamp"]);
});

test("a Nextcloud set up anew counts from one again and loses no answer", async () => {
  const { engine, form } = await open("zammad");
  engine.cloud.submit(form, QUESTION);
  await engine.settle();

  Object.assign(engine.cloud, { forms: [], numbers: 0 });
  const again = engine.cloud.form({ hash: "another", description: NOTICE, questions: QUESTIONS });
  await engine.run();
  engine.later(() => engine.cloud.submit(again, { ...QUESTION, topic: "New start" }));
  await engine.settle();
  assert.deepEqual(titles(engine), ["Broken lamp", "New start"]);
});

test("the plan names an answer by its number and holds nothing a person wrote", async () => {
  const { engine, form } = await open("zammad", { dry_run: true });
  engine.cloud.submit(form, QUESTION);
  const [{ text, key, revision }] = await engine.plan();
  assert.equal(text, 'Make a ticket out of answer 1 of the form "Ask us"');
  assert.doesNotMatch(`${key} ${revision}`, /lamp|dora/);
  await engine.run();
  assert.equal(engine.writes, 0);
});

test("wrong settings are refused before anything is read", () => {
  const { rules, settings } = world("zammad");
  const [form] = settings.forms;
  const refuses = (changes, expected) =>
    assert.throws(() => rules.check({ ...settings, forms: [{ ...form, ...changes }] }), { message: expected });
  assert.doesNotThrow(() => rules.check(settings));
  refuses({ notice: "" }, "A form needs notice");
  refuses({ owner: undefined, group: undefined }, "A form needs owner, group");
  refuses({ fields: { title: "topic" } }, "A form needs mail");
  refuses({ fields: { ...form.fields, color: "topic" } }, "A form cannot fill color");
  refuses({ fields: { ...form.fields, title: ["topic", "mail"] } }, "Only one question can fill title");
  refuses({ limit_per_day: 0 }, "A form needs a number above 0 as limit_per_day");
  assert.throws(() => rules.check({ ...settings, forms: [form, form] }), { message: "A form stands in the settings twice" });
  assert.throws(() => rules.check({ ...settings, zammad: {} }), { message: "Missing settings: zammad.url, zammad.token" });
});
