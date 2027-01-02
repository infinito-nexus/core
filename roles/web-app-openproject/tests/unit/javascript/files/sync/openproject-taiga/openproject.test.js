"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PERSON, World } = require("./_world");

const readLeft = async (world) => (await world.rules.read(world.context)).projects[0].left;

test("every page of a long list is read", async () => {
  const world = new World();
  world.openproject.pageSize = 2;
  for (const subject of ["a", "b", "c", "d", "e"]) {
    world.openproject.add(world.garden.left, { subject }, PERSON);
  }
  assert.deepEqual((await readLeft(world)).items.story.map(({ title }) => title), ["a", "b", "c", "d", "e"]);
});

test("closed items are read too, items of another type are not", async () => {
  const world = new World();
  world.openproject.add(world.garden.left, { subject: "Done", status: "Closed" }, PERSON);
  world.openproject.add(world.garden.left, { subject: "A phase", type: "Phase" }, PERSON);
  assert.deepEqual((await readLeft(world)).items.story.map(({ title }) => title), ["Done"]);
});

test("an item of a subproject never leaves OpenProject", async () => {
  const world = new World();
  const inner = world.openproject.addProject("garden-inner", { public: false, members: [] });
  world.openproject.add(world.garden.left, { subject: "Outer" }, PERSON);
  const list = world.openproject.answer.bind(world.openproject);
  world.openproject.add(inner, { subject: "Inner" }, PERSON);
  world.openproject.answer = (call) => {
    if (call.path.endsWith("/api/v3/work_packages")) {
      call.query.set("filters", call.query.get("filters").replace(`"${world.garden.left.id}"`, `"${world.garden.left.id}","${inner.id}"`));
      const answer = list(call);
      assert.equal(answer.json.count, 2);
      return answer;
    }
    return list(call);
  };
  assert.deepEqual((await readLeft(world)).items.story.map(({ title }) => title), ["Outer"]);
});

test("a type the project does not have is named, and the other ones are synced", async () => {
  const world = new World();
  world.garden.left.types = ["User story", "Task"];
  world.openproject.add(world.garden.left, { subject: "One" }, PERSON);
  const texts = (await world.plan()).map(({ dry_run, text }) => [dry_run === true, text]);
  assert.deepEqual(texts, [
    [true, "Project garden: the kind epic is not synced, because it is switched off in OpenProject"],
    [false, "Project garden: create story #101 of OpenProject in Taiga"],
    [true, "Project garden: the kind issue is not synced, because it is switched off in OpenProject"],
  ]);
});

test("another field a person changes during the run is kept", async () => {
  const world = new World();
  const left = world.openproject.add(world.garden.left, { subject: "One" }, PERSON);
  await world.run();
  world.later(() => world.taiga.change(world.taiga.items[0], { subject: "Two" }, PERSON));
  const [action] = await world.plan();
  world.later(() => world.openproject.change(left, { status: "Closed" }, PERSON));
  await world.rules.apply(action, world.context);
  assert.deepEqual([left.subject, left.status], ["Two", "Closed"]);
});

test("a change a person saves in the same moment is refused by the version and not overwritten", async () => {
  const world = new World();
  const left = world.openproject.add(world.garden.left, { subject: "One" }, PERSON);
  await world.run();
  world.later(() => world.taiga.change(world.taiga.items[0], { subject: "Two" }, PERSON));
  world.failing = ({ app, method }) => {
    if (app === world.openproject && method === "PATCH") {
      world.openproject.change(left, { subject: "Three" }, PERSON);
    }
    return false;
  };
  await assert.rejects(world.run(), { status: 409 });
  assert.equal(left.subject, "Three");
});

for (const due of ["2026-02-04", null]) {
  test(`the first task below a story leaves its finish date ${due} alone`, async () => {
    const world = new World();
    const story = world.taiga.add(world.garden.right, { subject: "Dig", due_date: due }, PERSON);
    await world.settle();
    world.taiga.add(world.garden.right, { kind: "tasks", subject: "Find a spade", user_story: story.id, due_date: "2026-02-02" }, PERSON);
    await world.settle();
    const [dig, spade] = world.openproject.items;
    assert.deepEqual([spade.parent, spade.dueDate], [dig.id, "2026-02-02"]);
    assert.deepEqual([dig.dueDate, story.due_date], [due, due]);
  });
}

test("a story that moves below an epic leaves the dates of the epic alone", async () => {
  const world = new World();
  const epic = world.openproject.add(world.garden.left, { subject: "Garden", type: "Epic", startDate: "2026-02-02", dueDate: "2026-02-27" }, PERSON);
  await world.settle();
  const [garden] = world.taiga.items;
  const story = world.taiga.add(world.garden.right, { subject: "Dig", due_date: "2026-02-04" }, PERSON);
  await world.settle();
  world.later(() => world.taiga.change(story, { epics: [garden.id] }, PERSON));
  await world.settle();
  assert.equal(world.openproject.items.find(({ subject }) => subject === "Dig").parent, epic.id);
  assert.deepEqual([epic.startDate, epic.dueDate], ["2026-02-02", "2026-02-27"]);
});

test("dates a person lets follow from the children go on following", async () => {
  const world = new World();
  const { left } = world.garden;
  const story = world.openproject.add(left, { subject: "Dig" }, PERSON);
  world.openproject.add(left, { subject: "Find a spade", type: "Task", parent: story.id, dueDate: "2026-02-02" }, PERSON);
  await world.settle();
  world.taiga.add(world.garden.right, { kind: "tasks", subject: "Sharpen it", user_story: world.taiga.items[0].id, due_date: "2026-02-05" }, PERSON);
  await world.settle();
  assert.deepEqual([story.scheduleManually, story.dueDate], [false, "2026-02-05"]);
  assert.equal(world.taiga.items[0].due_date, "2026-02-05");
});

test("the later change of the sprint stands, also when the item changed again since", async () => {
  const world = new World();
  const dates = { startDate: "2026-02-02", endDate: "2026-02-13" };
  const [spring, summer] = ["Spring", "Summer"].map((name) => world.openproject.addVersion(world.garden.left, { name, ...dates }));
  const item = world.openproject.add(world.garden.left, { subject: "Dig" }, PERSON);
  await world.settle();
  world.later(() => world.openproject.change(item, { version: spring.id }, PERSON));
  const sprint = world.taiga.sprints.find(({ name }) => name === "Summer");
  world.later(() => world.taiga.change(world.taiga.items[0], { milestone: sprint.id }, PERSON));
  world.later(() => world.openproject.change(item, { subject: "Dig deep" }, PERSON));
  await world.settle();
  assert.equal(item.version, summer.id);
});

test("in a public project only a member is assigned, although everybody reads it", async () => {
  const world = new World({ settings: { projects: [{ openproject: "yard", taiga: "team-yard", public: true }] } });
  world.openproject.addProject("yard", { public: true, members: ["users/1", "users/2"] });
  const yard = world.taiga.addProject("team-yard", { is_private: false, members: [{ id: 1 }, { id: 12 }, { id: 13 }] });
  world.taiga.add(yard, { subject: "For a member", assigned_to: 12 }, PERSON);
  world.taiga.add(yard, { subject: "For a reader", assigned_to: 13 }, PERSON);
  await world.settle();
  assert.deepEqual(world.openproject.items.map(({ assignee }) => assignee), [2, null]);
});

test("a version another project shares is not taken for a sprint of this one", async () => {
  const world = new World();
  const other = world.openproject.addProject("shed", { public: false, members: [] });
  world.openproject.addVersion(other, { name: "Theirs" });
  world.openproject.addVersion(world.garden.left, { name: "Ours" });
  assert.deepEqual((await readLeft(world)).items.sprint.map(({ title }) => title), ["Ours"]);
});
