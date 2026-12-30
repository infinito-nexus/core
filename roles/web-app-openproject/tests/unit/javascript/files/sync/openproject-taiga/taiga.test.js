"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PERSON, World } = require("./_world");

test("the list is asked for without pages", async () => {
  const world = new World();
  await world.run();
  const [list] = world.calls.filter(({ path }) => path.endsWith("/userstories"));
  assert.equal(list.headers["x-disable-pagination"], "True");
});

test("a field that was never changed counts from the creation of its item", async () => {
  const world = new World();
  const left = world.openproject.add(world.garden.left, { subject: "Shared", status: "New" }, PERSON);
  const right = world.later(() => world.taiga.add(world.garden.right, { subject: "Shared", status: "Done" }, PERSON));
  world.later(() => world.openproject.change(left, { status: "In progress" }, PERSON));
  world.later(() => world.taiga.change(right, { subject: "Shared" }, PERSON, "A comment later on"));
  world.settings = { ...world.settings, projects: [{ ...world.settings.projects[0], confirmed: true }] };
  await world.run();
  assert.equal(right.status, "In progress");
});

test("a project that is not there stops the run", async () => {
  const world = new World({ settings: { projects: [{ openproject: "garden", taiga: "unknown" }] } });
  await assert.rejects(world.run(), { status: 404 });
});
