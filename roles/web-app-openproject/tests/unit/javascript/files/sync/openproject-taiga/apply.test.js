"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { ANNA, BERT, PERSON, PublicError, World } = require("./_world");

const NAMES = {
  epic: { type: "Epic", kind: "epics" },
  story: { type: "User story", kind: "userstories" },
  task: { type: "Task", kind: "tasks" },
  issue: { type: "Bug", kind: "issues" },
};

const pick = (item, ...fields) => Object.fromEntries(fields.map((field) => [field, item[field]]));
const only = (list) => {
  assert.equal(list.length, 1);
  return list[0];
};

async function synced(fields = {}) {
  const world = new World();
  const left = world.openproject.add(world.garden.left, { subject: "Water the roses", ...fields }, PERSON);
  await world.settle();
  return { world, left, right: only(world.taiga.items) };
}

for (const [kind, { type, kind: path }] of Object.entries(NAMES)) {
  test(`a new ${kind} arrives with its text, status and person, both ways`, async () => {
    const world = new World();
    const { openproject, taiga, garden } = world;
    await world.settle();
    openproject.add(garden.left, { type, subject: "From the left", description: "Words", status: "On hold", assignee: ANNA.openproject }, PERSON);
    taiga.add(garden.right, { kind: path, subject: "From the right", description: "More", assigned_to: BERT.taiga }, PERSON);
    await world.settle();
    const right = taiga.items.find(({ subject }) => subject === "From the left");
    const left = openproject.items.find(({ subject }) => subject === "From the right");
    assert.deepEqual(pick(right, "kind", "description", "assigned_to"), { kind: path, description: "Words", assigned_to: ANNA.taiga });
    assert.notEqual(right.status, "New");
    assert.deepEqual(pick(left, "type", "description", "assignee"), { type, description: "More", assignee: BERT.openproject });
  });

  test(`a changed text, person and title of a ${kind} arrive, both ways`, async () => {
    const world = new World();
    const { openproject, taiga, garden } = world;
    const left = openproject.add(garden.left, { type, subject: "One" }, PERSON);
    await world.settle();
    const right = only(taiga.items);
    world.later(() => openproject.change(left, { description: "Left words", assignee: ANNA.openproject }, PERSON));
    await world.settle();
    assert.deepEqual(pick(right, "description", "assigned_to"), { description: "Left words", assigned_to: ANNA.taiga });
    world.later(() => taiga.change(right, { description: "Right words", assigned_to: null, subject: "Two" }, PERSON));
    await world.settle();
    assert.deepEqual(pick(left, "description", "assignee", "subject"), { description: "Right words", assignee: null, subject: "Two" });
  });
}

test("a sprint and a version belong together, both ways", async () => {
  const world = new World();
  const { openproject, taiga, garden } = world;
  await world.settle();
  openproject.addVersion(garden.left, { name: "Spring", startDate: "2026-03-02", endDate: "2026-03-13" });
  taiga.addSprint(garden.right, { name: "Summer", estimated_start: "2026-06-01", estimated_finish: "2026-06-12" }, PERSON);
  await world.settle();
  const spring = taiga.sprints.find(({ name }) => name === "Spring");
  const summer = openproject.versions.find(({ name }) => name === "Summer");
  assert.deepEqual(pick(spring, "estimated_start", "estimated_finish"), { estimated_start: "2026-03-02", estimated_finish: "2026-03-13" });
  assert.deepEqual(pick(summer, "startDate", "endDate"), { startDate: "2026-06-01", endDate: "2026-06-12" });
  world.later(() => taiga.changeSprint(spring, { estimated_finish: "2026-03-20" }));
  world.later(() => openproject.changeVersion(summer, { name: "Late summer" }));
  await world.settle();
  assert.equal(openproject.versions.find(({ name }) => name === "Spring").endDate, "2026-03-20");
  assert.ok(taiga.sprints.some(({ name }) => name === "Late summer"));
});

test("a version without dates is named, because a sprint needs them", async () => {
  const world = new World();
  world.openproject.addVersion(world.garden.left, { name: "Some day" });
  const actions = await world.plan();
  assert.deepEqual(actions.map(({ dry_run, text }) => [dry_run, text]), [
    [true, "Project garden: the start date (empty) of sprint #101 of OpenProject has no counterpart in Taiga"],
    [true, "Project garden: the end date (empty) of sprint #101 of OpenProject has no counterpart in Taiga"],
  ]);
});

test("the dates of a sprint both sides moved: the later one stands, the other one is kept in the version", async () => {
  const world = new World();
  const version = world.openproject.addVersion(world.garden.left, { name: "Spring", startDate: "2026-03-02", endDate: "2026-03-13", description: "Goals" });
  await world.settle();
  const sprint = only(world.taiga.sprints);
  world.later(() => world.openproject.changeVersion(version, { endDate: "2026-03-16" }));
  world.later(() => world.taiga.changeSprint(sprint, { estimated_finish: "2026-03-20" }));
  await world.settle();
  assert.equal(version.endDate, "2026-03-20");
  assert.match(version.description, /^Goals\n\nBoth applications changed the end date.*2026-03-16$/s);
});

test("a story finds its sprint and its epic, a task its story, all new in one run", async () => {
  const world = new World();
  const { openproject, taiga, garden } = world;
  const version = openproject.addVersion(garden.left, { name: "Spring", startDate: "2026-03-02", endDate: "2026-03-13" });
  const epic = openproject.add(garden.left, { type: "Epic", subject: "Garden" }, PERSON);
  const story = openproject.add(garden.left, { subject: "Roses", parent: epic.id, version: version.id }, PERSON);
  openproject.add(garden.left, { type: "Task", subject: "Buy a can", parent: story.id }, PERSON);
  await world.run();
  const [rightEpic, rightStory, rightTask] = ["Garden", "Roses", "Buy a can"].map((name) => taiga.items.find(({ subject }) => subject === name));
  assert.equal(rightStory.milestone, only(taiga.sprints).id);
  assert.deepEqual(rightStory.epics, [rightEpic.id]);
  assert.equal(rightTask.user_story, rightStory.id);
});

test("a task moved to another story, and a story moved to another epic, move on the other side", async () => {
  const world = new World();
  const { openproject, taiga, garden } = world;
  const epics = ["A", "B"].map((subject) => taiga.add(garden.right, { kind: "epics", subject }, PERSON));
  const stories = ["One", "Two"].map((subject) => taiga.add(garden.right, { subject, epics: [epics[0].id] }, PERSON));
  const task = taiga.add(garden.right, { kind: "tasks", subject: "Do it", user_story: stories[0].id }, PERSON);
  await world.settle();
  const find = (name) => openproject.items.find(({ subject }) => subject === name);
  assert.equal(find("Do it").parent, find("One").id);
  assert.equal(find("One").parent, find("A").id);
  world.later(() => {
    taiga.change(task, { user_story: stories[1].id }, PERSON);
    openproject.change(find("One"), { parent: find("B").id }, PERSON);
    openproject.change(find("Two"), { parent: null }, PERSON);
  });
  await world.settle();
  assert.equal(find("Do it").parent, find("Two").id);
  assert.deepEqual(stories.map((story) => story.epics), [[epics[1].id], []]);
});

test("a parent of another kind stays in OpenProject and is not taken off", async () => {
  const world = new World();
  const phase = world.openproject.add(world.garden.left, { type: "Phase", subject: "Phase" }, PERSON);
  const story = world.openproject.add(world.garden.left, { subject: "Roses", parent: phase.id }, PERSON);
  await world.settle();
  world.later(() => world.taiga.change(only(world.taiga.items), { subject: "Red roses" }, PERSON));
  await world.settle();
  assert.deepEqual(pick(story, "subject", "parent"), { subject: "Red roses", parent: phase.id });
});

test("the status in one app and the date in the other, changed at the same time, are both kept", async () => {
  const { world, left, right } = await synced();
  world.later(() => {
    world.taiga.change(right, { status: "In progress" }, PERSON);
    world.openproject.change(left, { dueDate: "2026-02-03" }, PERSON);
  });
  await world.settle();
  assert.deepEqual(pick(left, "status", "dueDate"), { status: "In progress", dueDate: "2026-02-03" });
  assert.deepEqual(pick(right, "status", "due_date"), { status: "In progress", due_date: "2026-02-03" });
  assert.deepEqual([...world.openproject.comments(left), ...world.taiga.comments(right)], []);
});

test("a date on a day off stays the same day in OpenProject", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.taiga.change(right, { due_date: "2026-02-07" }, PERSON));
  await world.settle();
  assert.deepEqual([left.dueDate, right.due_date], ["2026-02-07", "2026-02-07"]);
});

test("the person both sides changed: the later one stands, the other one is named in a comment", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.taiga.change(right, { assigned_to: BERT.taiga }, PERSON));
  world.later(() => world.openproject.change(left, { assignee: ANNA.openproject }, PERSON));
  await world.settle();
  assert.deepEqual([left.assignee, right.assigned_to], [ANNA.openproject, ANNA.taiga]);
  for (const comments of [world.openproject.comments(left), world.taiga.comments(right)]) {
    assert.match(only(comments), /assigned person.*Taiga was:\n\nbert$/s);
  }
});

test("a second epic in Taiga, put before the synced one, moves nothing in OpenProject", async () => {
  const world = new World();
  const { openproject, taiga, garden } = world;
  const [first, second] = ["A", "B"].map((subject) => taiga.add(garden.right, { kind: "epics", subject }, PERSON));
  const story = taiga.add(garden.right, { subject: "One", epics: [first.id] }, PERSON);
  await world.settle();
  const parent = () => {
    const { parent: id } = openproject.items.find(({ subject }) => subject === "One");
    return openproject.items.find((item) => item.id === id)?.subject;
  };
  world.later(() => Object.assign(story, { epics: [second.id, first.id] }));
  assert.equal(await world.run(), 0);
  assert.equal(parent(), "A");
  world.later(() => Object.assign(story, { epics: [second.id] }));
  await world.settle();
  assert.equal(parent(), "B");
});

test("an epic the story has already is not added a second time", async () => {
  const world = new World();
  const { openproject, taiga, garden } = world;
  const [first, second, third] = ["A", "B", "C"].map((subject) => taiga.add(garden.right, { kind: "epics", subject }, PERSON));
  const story = taiga.add(garden.right, { subject: "One", epics: [first.id] }, PERSON);
  await world.settle();
  story.epics = [third.id, first.id, second.id];
  const left = (wanted) => openproject.items.find(({ subject }) => subject === wanted);
  world.later(() => openproject.change(left("One"), { parent: left("B").id }, PERSON));
  await world.settle();
  assert.deepEqual(story.epics, [third.id, second.id]);
  assert.equal(left("One").parent, left("B").id);
});

test("a person the other app does not know is named, and the rest of the item goes over", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.change(left, { assignee: 99, subject: "Water all roses" }, PERSON));
  await world.run();
  const actions = await world.plan();
  assert.match(only(actions).text, /the assigned person "99" of story #101 of OpenProject has no counterpart in Taiga/);
  assert.deepEqual(pick(right, "subject", "assigned_to"), { subject: "Water all roses", assigned_to: null });
});

for (const gone of ["openproject", "taiga"]) {
  test(`an item deleted in ${gone} is closed and marked on the other side, and stays there`, async () => {
    const { world, left, right } = await synced();
    const items = { openproject: left, taiga: right };
    const stays = gone === "taiga" ? "openproject" : "taiga";
    world.later(() => world[gone].delete(items[gone]));
    await world.settle();
    assert.equal(items[stays].status, stays === "taiga" ? "Done" : "Closed");
    const mark = gone === "taiga" ? /^It was deleted in Taiga\. / : /^It was deleted in OpenProject, or moved to a project the sync cannot see\. /;
    assert.match(only(world[stays].comments(items[stays])), mark);
    assert.equal(world[stays].items.length, 1);
    assert.equal(world[gone].items.length, 0);
    world.later(() => world[stays].change(items[stays], { subject: "Still here" }, PERSON));
    assert.equal(await world.run(), 0);
  });
}

test("a work package moved out of sight is not called deleted for sure, one moved into sight stays open", async () => {
  for (const hidden of [true, false]) {
    const { world, left, right } = await synced();
    const shed = world.openproject.addProject("shed", { public: false, members: ["users/2"], hidden });
    world.later(() => Object.assign(left, { project: shed.id }));
    const actions = await world.plan();
    assert.match(only(actions).text, hidden ? /deleted in OpenProject, or moved to a project the sync cannot see$/ : /left the project/);
    await world.settle();
    assert.equal(right.status, hidden ? "Done" : "New");
  }
});

const elsewhere = {
  openproject: (world) => world.openproject.addProject("shed", { public: false, members: ["users/1", "users/2"] }),
  taiga: (world) => world.taiga.addProject("team-shed", { is_private: true, members: [{ id: 1 }, { id: 12 }] }),
};

async function refusesAll(world, actions) {
  const { writes } = world;
  for (const action of actions) {
    await assert.rejects(world.rules.apply(action, world.context), PublicError);
  }
  assert.equal(world.writes, writes);
}

for (const app of ["openproject", "taiga"]) {
  test(`an item of ${app} that moves to another project during a run gets nothing and gives nothing away`, async () => {
    const { world, left, right } = await synced();
    const items = { openproject: left, taiga: right };
    for (const side of ["openproject", "taiga"]) {
      world.later(() => world[side].change(items[side], { subject: `Title of ${side}` }, PERSON));
      world.later(() => world[side].say(items[side], `Words of ${side}`, PERSON));
      world.later(() => world[side].attach(items[side], { name: "plan.txt", bytes: side }, PERSON));
    }
    const actions = await world.plan();
    assert.deepEqual(actions.map(({ do: work }) => work), ["link", "talk", "talk", "talk", "talk"]);
    world.later(() => Object.assign(items[app], { project: elsewhere[app](world).id }));
    await refusesAll(world, actions);
  });

  test(`an item of ${app} that moves away while its counterpart is deleted is neither closed nor marked`, async () => {
    const { world, left, right } = await synced();
    const items = { openproject: left, taiga: right };
    const gone = app === "taiga" ? "openproject" : "taiga";
    world.later(() => world[gone].delete(items[gone]));
    const actions = await world.plan();
    assert.deepEqual(actions.map(({ do: work }) => work), ["close"]);
    world.later(() => Object.assign(items[app], { project: elsewhere[app](world).id }));
    await refusesAll(world, actions);
  });
}

for (const [app, place] of [["openproject", "left"], ["taiga", "right"]]) {
  test(`a new item of ${app} that moves to another project before it goes over is not copied`, async () => {
    const world = new World();
    await world.settle();
    const item = world[app].add(world.garden[place], { subject: "Water the roses" }, PERSON);
    const actions = await world.plan();
    world.later(() => Object.assign(item, { project: elsewhere[app](world).id, description: "Only for the shed" }));
    await refusesAll(world, actions);
    assert.deepEqual(world[app === "taiga" ? "openproject" : "taiga"].items, []);
  });
}

test("a deleted sprint is closed and marked, both ways", async () => {
  const world = new World();
  const { openproject, taiga, garden } = world;
  const dates = { startDate: "2026-03-02", endDate: "2026-03-13" };
  const [spring, autumn] = ["Spring", "Autumn"].map((name) => openproject.addVersion(garden.left, { name, ...dates }));
  await world.settle();
  world.later(() => {
    taiga.delete(taiga.sprints.find(({ name }) => name === "Spring"));
    openproject.delete(autumn);
  });
  await world.settle();
  assert.equal(spring.status, "closed");
  assert.match(spring.description, /^It was deleted in Taiga\./);
  assert.deepEqual(pick(only(taiga.sprints), "name", "closed"), { name: "Autumn (deleted in OpenProject)", closed: true });
});

test("a restart between closing and remembering says it once", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.taiga.delete(right));
  const { savePair } = world.state;
  world.state.savePair = async () => {
    throw new Error("the container stopped");
  };
  await assert.rejects(world.run(), /stopped/);
  world.state.savePair = savePair;
  await world.settle();
  assert.equal(world.openproject.comments(left).length, 1);
});

test("an item that only became another kind is not taken for deleted", async () => {
  const { world, left, right } = await synced();
  world.later(() => Object.assign(left, { type: "Phase" }));
  assert.match(only(await world.plan()).text, /story #1 of Taiga is not synced any more/);
  await world.run();
  assert.equal(right.status, "New");
});

test("an answer that is no 'not found' stops the run instead of closing an item", async () => {
  const { world, right, left } = await synced();
  world.later(() => world.taiga.delete(right));
  world.failing = ({ path }) => path.endsWith(`/userstories/${right.id}`);
  await assert.rejects(world.run(), PublicError);
  assert.equal(left.status, "New");
});

test("a restart after the creation loses no reference", async () => {
  const world = new World();
  const { openproject, taiga, garden } = world;
  const epic = openproject.add(garden.left, { type: "Epic", subject: "Garden" }, PERSON);
  const story = openproject.add(garden.left, { subject: "Roses", parent: epic.id }, PERSON);
  world.failing = ({ path }) => path.endsWith("/related_userstories");
  await assert.rejects(world.run(), PublicError);
  world.failing = () => false;
  await world.settle();
  const right = only(taiga.items.filter(({ subject }) => subject === "Roses"));
  assert.deepEqual(right.epics, [taiga.items.find(({ subject }) => subject === "Garden").id]);
  assert.equal(story.parent, epic.id);
});
