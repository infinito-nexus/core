"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PERSON, PublicError, SETTINGS, World } = require("./_world");

const DEVELOPMENT = ["development"];

async function synced(settings) {
  const world = new World(settings);
  const ticket = world.zammad.add({ title: "The gate squeaks", tags: DEVELOPMENT, priority: "3 high" });
  await world.settle();
  return { world, ticket, item: world.openproject.items[0] };
}

test("a ticket with the chosen tag becomes one work package with title, link and priority", async () => {
  const { world, item } = await synced();
  assert.equal(world.openproject.items.length, 1);
  assert.deepEqual([item.subject, item.type, item.priority], ["The gate squeaks", "Task", "High"]);
  assert.equal(item.description, "[Ticket 71001](https://help.example/#ticket/zoom/1)");
});

test("neither the text of the ticket nor its customer leaves Zammad", async () => {
  const { world } = await synced();
  const sent = JSON.stringify(world.calls.filter(({ app, method }) => app === world.openproject && method !== "GET").map(({ json }) => json));
  assert.doesNotMatch(sent, /Dora|dora/);
});

test("a ticket without the tag, a closed one and one of another group stay in Zammad", async () => {
  const world = new World({ settings: { rules: [{ tag: "development", group: "Workshop", project: "garden" }] } });
  world.zammad.add({ title: "No tag", group: "Workshop" });
  world.zammad.add({ title: "Closed", group: "Workshop", tags: DEVELOPMENT, state: "closed" });
  world.zammad.add({ title: "Other group", tags: DEVELOPMENT });
  assert.deepEqual(await world.plan(), []);
});

test("a rule with a group alone takes every open ticket of it, more than one page of them", async () => {
  const world = new World({ settings: { rules: [{ group: "Workshop", project: "garden" }] } });
  for (let count = 0; count < 201; count += 1) {
    world.zammad.add({ title: `Ticket ${count}`, group: "Workshop" });
  }
  assert.equal((await world.plan()).length, 201);
});

test("a ticket two rules name becomes one work package, by the first rule", async () => {
  const rules = [...SETTINGS.rules, { group: "Users", project: "kitchen" }];
  const world = new World({ settings: { rules } });
  world.openproject.addProject("kitchen", { public: false, members: [] });
  world.zammad.add({ title: "Both", tags: DEVELOPMENT });
  await world.settle();
  assert.deepEqual(world.openproject.items.map(({ project }) => project), [world.garden.id]);
});

test("a project that cannot be read fails alone, and its tickets wait for it", async () => {
  const world = new World({ settings: { rules: [{ tag: "urgent", project: "kitchen" }, ...SETTINGS.rules] } });
  world.zammad.add({ title: "Both rules", tags: ["urgent", ...DEVELOPMENT] });
  world.zammad.add({ title: "Garden only", tags: DEVELOPMENT });
  const [broken, ...rest] = await world.plan();
  assert.equal(broken.key, "project kitchen");
  await assert.rejects(world.rules.apply(broken, world.context), { status: 404 });
  await Promise.all(rest.map((action) => world.rules.apply(action, world.context)));
  assert.deepEqual(world.openproject.items.map(({ subject }) => subject), ["Garden only"]);
  const kitchen = world.openproject.addProject("kitchen", { public: false, members: [] });
  await world.settle();
  assert.deepEqual(world.openproject.items.map(({ subject, project }) => [subject, project]), [
    ["Garden only", world.garden.id],
    ["Both rules", kitchen.id],
  ]);
});

test("a run that ended between the work package and its pair creates no second one", async () => {
  const world = new World();
  world.zammad.add({ title: "The gate squeaks", tags: DEVELOPMENT });
  const { savePair } = world.state;
  world.state.savePair = async () => {
    throw new Error("the engine stopped");
  };
  await assert.rejects(world.run());
  world.state.savePair = savePair;
  await world.settle();
  assert.equal(world.openproject.items.length, 1);
});

test("a closed work package puts one internal note into the ticket, which stays open", async () => {
  const { world, ticket, item } = await synced();
  world.openproject.change(item, { status: "Closed" }, PERSON);
  await world.settle();
  assert.deepEqual(world.zammad.notes(ticket), [`The work package https://work.example/work_packages/${item.id} is closed.`]);
  assert.equal(ticket.state, "new");
  assert.equal(await world.run(), 0);
});

test("a work package closed again after a pause puts a second note into the ticket", async () => {
  const { world, ticket, item } = await synced();
  world.openproject.change(item, { status: "Closed" }, PERSON);
  await world.settle();
  world.openproject.change(item, { status: "In progress" }, PERSON);
  await world.settle();
  assert.equal(world.zammad.notes(ticket).length, 1);
  world.openproject.change(item, { status: "Closed" }, PERSON);
  await world.settle();
  assert.equal(world.zammad.notes(ticket).length, 2);
});

test("a run that ended after the note does not repeat it", async () => {
  const { world, ticket, item } = await synced();
  world.openproject.change(item, { status: "Closed" }, PERSON);
  const { savePair } = world.state;
  world.state.savePair = async () => {
    throw new Error("the engine stopped");
  };
  await assert.rejects(world.run());
  world.state.savePair = savePair;
  await world.settle();
  assert.equal(world.zammad.notes(ticket).length, 1);
});

test("a deleted work package is neither made again nor does it touch the ticket", async () => {
  const { world, ticket, item } = await synced();
  world.openproject.delete(item);
  assert.equal(await world.run(), 0);
  assert.deepEqual(world.zammad.notes(ticket), []);
});

test("a deleted ticket leaves its work package alone", async () => {
  const { world, ticket, item } = await synced();
  world.zammad.delete(ticket);
  world.openproject.change(item, { status: "Closed" }, PERSON);
  await world.settle();
  assert.equal(world.openproject.items.length, 1);
  assert.equal(world.logged.length, 1);
});

test("nothing goes into a project everybody can read, and the page of the runs says why", async () => {
  const world = new World({ public: true });
  world.zammad.add({ title: "The gate squeaks", tags: DEVELOPMENT });
  const [action] = await world.plan();
  assert.equal(action.dry_run, true);
  assert.match(action.text, /71001 .*everybody can read the project garden/);
  assert.equal(await world.run(), 0);
});

test("a priority without an entry becomes the default one, and the text of the action says so", async () => {
  const world = new World();
  world.zammad.add({ title: "The gate squeaks", tags: DEVELOPMENT, priority: "4 urgent" });
  const [{ text }] = await world.plan();
  assert.match(text, /4 urgent has no entry/);
  await world.settle();
  assert.equal(world.openproject.items[0].priority, "Normal");
});

test("the text of an action holds no title", async () => {
  const { world, item } = await synced();
  world.openproject.change(item, { status: "Closed" }, PERSON);
  world.zammad.add({ title: "The gate squeaks", tags: DEVELOPMENT });
  assert.doesNotMatch(JSON.stringify((await world.plan()).map(({ key, revision, text }) => [key, revision, text])), /squeaks/);
});

test("a project without the wanted type stops the run and names both", async () => {
  const world = new World({ settings: { type: "Repair" } });
  await assert.rejects(world.plan(), /garden .*Repair/);
});

test("a rule without a project, without tag and group, or with an unknown group is refused at the start", () => {
  const { rules } = new World();
  const refuses = (entry, expected) => assert.throws(() => rules.check({ ...SETTINGS, rules: [entry] }), expected);
  refuses({ tag: "development" }, PublicError);
  refuses({ project: "garden" }, PublicError);
  refuses({ project: "garden", group: "Cellar" }, /Cellar/);
  assert.throws(() => rules.check({ ...SETTINGS, type: "" }), /type/);
  rules.check(SETTINGS);
});
