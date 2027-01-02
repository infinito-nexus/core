"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PERSON, World } = require("./_world");

const DEVELOPMENT = ["development"];

test("the work package of ticket 12 is not taken for the one of ticket 1", async () => {
  const world = new World();
  const description = "[Ticket 71012](https://help.example/#ticket/zoom/12)";
  world.openproject.add(world.garden, { subject: "Another ticket", description }, PERSON);
  world.zammad.add({ title: "The gate squeaks", tags: DEVELOPMENT });
  await world.settle();
  assert.deepEqual(world.openproject.items.map(({ subject }) => subject), ["Another ticket", "The gate squeaks"]);
});

test("a closed work package is noticed among more than one question to OpenProject may name", async () => {
  const world = new World();
  for (let count = 0; count < 101; count += 1) {
    world.zammad.add({ title: `Ticket ${count}`, tags: DEVELOPMENT });
  }
  await world.settle();
  const last = world.openproject.items.at(-1);
  world.openproject.change(last, { status: "Closed" }, PERSON);
  assert.deepEqual((await world.plan()).map(({ workPackage }) => workPackage), [String(last.id)]);
});
