"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { openproject } = require("../../../../../../files/javascript/sync/keycloak-openproject/openproject");
const { PERSON, SETTINGS, World } = require("./_world");

const STRANGER = 3;
const TITLE = "Start of anna";
const TASKS = ["Give a key", "Show the workplace"];

const connect = (world) => openproject(world.helpers, SETTINGS.openproject);
const problemOf = async (world, { group = "Care", type = "Task" } = {}) => (await connect(world).project("people", group, type)).problem;

async function listed(world, tasks = TASKS) {
  const target = connect(world);
  return target.list(await target.project("people", "Care", "Task"), TITLE, tasks);
}

test("a private project with the group and the account of the sync alone is fine", async () => {
  assert.equal(await problemOf(new World()), null);
});

test("a project somebody else could read is refused, and the reason names no person", async () => {
  assert.match(await problemOf(new World({ public: true })), /Everybody can read the project people/);
  const world = new World();
  world.project.members.push(`users/${STRANGER}`);
  const problem = await problemOf(world);
  assert.match(problem, /members that do not belong to the group Care/);
  assert.doesNotMatch(problem, /Bert|3/);
  const second = new World();
  second.openproject.addGroup(second.project, "Others", [STRANGER]);
  assert.match(await problemOf(second), /members that do not belong to the group Care/);
});

test("a project without the group or without the type is refused", async () => {
  assert.match(await problemOf(new World(), { group: "Kitchen" }), /group Kitchen is no member of the project people/);
  assert.match(await problemOf(new World(), { type: "Repair" }), /no type Repair/);
});

test("a list is one work package with one below it per task", async () => {
  const world = new World();
  assert.deepEqual(await listed(world), { id: String(world.openproject.items[0].id), made: true });
  assert.deepEqual(world.lists, [[TITLE, TASKS]]);
  assert.deepEqual([...new Set(world.openproject.items.map(({ type }) => type))], ["Task"]);
});

test("a list that was only begun is finished and not made twice", async () => {
  const world = new World();
  const { id } = await listed(world, TASKS.slice(0, 1));
  world.openproject.change(world.openproject.items[1], { status: "Closed" }, PERSON);
  assert.deepEqual(await listed(world), { id, made: false });
  assert.deepEqual(world.lists, [[TITLE, TASKS]]);
});

test("a closed list, one of a person and one with a longer title are left alone", async () => {
  const world = new World();
  await listed(world);
  world.openproject.change(world.openproject.items[0], { status: "Closed" }, PERSON);
  world.openproject.add(world.project, { subject: TITLE, type: "Task" }, PERSON);
  world.openproject.add(world.project, { subject: `${TITLE}lena`, type: "Task" }, 1);
  await listed(world);
  assert.deepEqual(world.lists.filter(([, tasks]) => tasks.length > 0), [
    [TITLE, TASKS],
    [TITLE, TASKS],
  ]);
});
