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

test("an item the sync account made is taken over only after a begun creation", async () => {
  const world = new World();
  await world.run();
  world.openproject.add(world.garden.left, { subject: "Same" }, PERSON);
  world.taiga.add(world.garden.right, { subject: "Same" }, BOT);
  assert.deepEqual(await linksOf(world), []);
});
