"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { pairOf } = require("../../../../../../files/javascript/sync/openproject-taiga/read");
const { BOT, PERSON, World } = require("./_world");

const linksOf = async (world) => {
  const { projects } = await world.rules.read(world.context);
  return projects[0].links.map(({ item }) => [item.left.title, item.right.title]);
};

test("a pair keeps what it knew and learns the new values", () => {
  const link = { item: { left: { id: "1" }, right: { id: "2" } }, known: { project: "garden", left: { title: "Old", status: "New" } } };
  assert.deepEqual(pairOf(link, { left: { title: "New" }, right: { title: "New" } }), {
    left: "1",
    right: "2",
    known: { project: "garden", left: { title: "New", status: "New" }, right: { title: "New" } },
  });
});

test("a title that several items share joins none of them", async () => {
  const world = new World();
  world.openproject.add(world.garden.left, { subject: "Twice" }, PERSON);
  world.openproject.add(world.garden.left, { subject: "Twice" }, PERSON);
  world.taiga.add(world.garden.right, { subject: "Twice" }, PERSON);
  assert.deepEqual(await linksOf(world), []);
});

test("equal titles are joined only when a project is switched on, not later", async () => {
  const world = new World();
  world.openproject.add(world.garden.left, { subject: "First" }, PERSON);
  await world.run();
  world.openproject.add(world.garden.left, { subject: "Weekly check" }, PERSON);
  world.taiga.add(world.garden.right, { subject: "Weekly check" }, PERSON);
  assert.deepEqual(await linksOf(world), [["First", "First"]]);
});

test("joins that a run could not finish are the same in the next one", async () => {
  const world = new World();
  world.openproject.add(world.garden.left, { subject: "Shared" }, PERSON);
  world.settings = { ...world.settings, projects: [{ ...world.settings.projects[0], confirmed: true }] };
  const right = world.taiga.add(world.garden.right, { subject: "Shared" }, PERSON);
  await world.plan();
  world.later(() => world.taiga.change(right, { subject: "Renamed" }, PERSON));
  assert.deepEqual(await linksOf(world), [["Shared", "Renamed"]]);
});

/** @returns {Promise<object>} a world whose last run ended between the creation of a copy and the note of its pair */
async function stopped(add) {
  const world = new World();
  await world.run();
  const source = add(world);
  const { state } = world;
  const save = state.savePair;
  state.savePair = async () => {
    throw new Error("the engine stopped");
  };
  await assert.rejects(world.run(), { message: "the engine stopped" });
  state.savePair = save;
  return { world, source };
}

const SOURCES = {
  openproject: { copies: "taiga", add: (world) => world.openproject.add(world.garden.left, { subject: "Roses" }, PERSON) },
  taiga: { copies: "openproject", add: (world) => world.taiga.add(world.garden.right, { subject: "Roses" }, PERSON) },
};

for (const [from, { copies, add }] of Object.entries(SOURCES)) {
  test(`a copy a person renames before its pair is known is not copied again, from ${from}`, async () => {
    const { world } = await stopped(add);
    const [copy] = world[copies].items;
    world.later(() => world[copies].change(copy, { subject: "Tulips" }, PERSON));
    const [hint, ...more] = await world.plan();
    assert.deepEqual(more.map(({ text }) => text), []);
    assert.equal(hint.dry_run, true);
    assert.match(hint.text, /^Project garden: (story #\d+ of \w+) waits, .* Give it the title again that \1 had when it was copied, or delete it\.$/);
    assert.doesNotMatch(JSON.stringify([hint.key, hint.text]), /Roses|Tulips/);
    await world.settle();
    assert.deepEqual([world.openproject.items.length, world.taiga.items.length], [1, 1]);

    world.later(() => world[copies].change(copy, { subject: "Roses" }, PERSON));
    await world.settle();
    world.later(() => world[copies].change(copy, { subject: "Tulips" }, PERSON));
    await world.settle();
    assert.deepEqual([world.openproject.items, world.taiga.items].map((items) => items.map(({ subject }) => subject)), [["Tulips"], ["Tulips"]]);
  });
}

test("other items are synced while a renamed copy waits", async () => {
  const { world } = await stopped(SOURCES.openproject.add);
  world.later(() => world.taiga.change(world.taiga.items[0], { subject: "Tulips" }, PERSON));
  world.taiga.add(world.garden.right, { subject: "Lilies" }, PERSON);
  await world.settle();
  assert.deepEqual(world.openproject.items.map(({ subject }) => subject), ["Roses", "Lilies"]);
  assert.deepEqual(world.taiga.items.map(({ subject }) => subject), ["Tulips", "Lilies"]);
});

test("a copy of a sprint a person renames before its pair is known is not copied again", async () => {
  const { world } = await stopped((one) => one.taiga.addSprint(one.garden.right, { name: "Sprint 1" }, PERSON));
  const [copy] = world.openproject.versions;
  world.later(() => world.openproject.changeVersion(copy, { name: "First sprint" }));
  const [hint, ...more] = await world.plan();
  assert.deepEqual([more.length, hint.dry_run], [0, true]);
  assert.match(hint.text, /^Project garden: sprint .* waits/);
  world.later(() => world.openproject.changeVersion(copy, { name: "Sprint 1" }));
  await world.settle();
  assert.deepEqual([world.openproject.versions.length, world.taiga.sprints.length], [1, 1]);
});

test("a sprint that never arrived is copied, whatever version a person made in the meantime", async () => {
  const world = new World();
  await world.run();
  world.taiga.addSprint(world.garden.right, { name: "Sprint 1" }, PERSON);
  world.failing = ({ method, path }) => method === "POST" && path.endsWith("/versions");
  await assert.rejects(world.run());
  world.failing = () => false;
  world.openproject.addVersion(world.garden.left, { name: "Release 2", startDate: "2026-02-02", endDate: "2026-02-13" });
  await world.settle();
  assert.deepEqual(world.openproject.versions.map(({ name }) => name).sort(), ["Release 2", "Sprint 1"]);
  assert.deepEqual(world.taiga.sprints.map(({ name }) => name).sort(), ["Release 2", "Sprint 1"]);
});

test("a creation the former version began does not wait for a version without dates", async () => {
  const world = new World();
  world.openproject.addVersion(world.garden.left, { name: "Some day" });
  await world.run();
  const sprint = world.taiga.addSprint(world.garden.right, { name: "Sprint 1" }, PERSON);
  await world.state.set(`creating sprint right ${sprint.id}`, { title: "Sprint 1" });
  await world.settle();
  assert.deepEqual(world.openproject.versions.map(({ name }) => name), ["Some day", "Sprint 1"]);
});

test("a creation that never arrived is made again, also beside an item the sync account made before", async () => {
  const world = new World();
  await world.run();
  world.openproject.add(world.garden.left, { subject: "Roses" }, PERSON);
  world.taiga.add(world.garden.right, { subject: "Older" }, BOT);
  world.failing = ({ method, path }) => method === "POST" && path.endsWith("/userstories");
  await assert.rejects(world.run());
  world.failing = () => false;
  await world.settle();
  assert.deepEqual(world.openproject.items.map(({ subject }) => subject).sort(), ["Older", "Roses"]);
  assert.deepEqual(world.taiga.items.map(({ subject }) => subject).sort(), ["Older", "Roses"]);
});

test("an item the sync account made is taken over only after a begun creation", async () => {
  const world = new World();
  await world.run();
  world.openproject.add(world.garden.left, { subject: "Same" }, PERSON);
  world.taiga.add(world.garden.right, { subject: "Same" }, BOT);
  assert.deepEqual(await linksOf(world), []);
});
