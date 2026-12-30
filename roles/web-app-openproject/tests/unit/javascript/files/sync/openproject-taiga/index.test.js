"use strict";

const assert = require("node:assert/strict");
const { createHmac } = require("node:crypto");
const test = require("node:test");

const { PERSON, PublicError, SETTINGS, World } = require("./_world");

const sign = (secret, body) => createHmac("sha1", secret).update(body).digest("hex");

async function synced(subject = "Water the roses", settings = {}) {
  const world = new World({ settings });
  const left = world.openproject.add(world.garden.left, { subject }, PERSON);
  await world.run();
  return { world, left, right: world.taiga.items[0] };
}

test("a user story of OpenProject appears in Taiga", async () => {
  const world = new World();
  world.openproject.add(world.garden.left, { subject: "Water the roses", status: "In progress" }, PERSON);
  await world.run();
  assert.deepEqual(world.titles("taiga"), ["Water the roses: In progress"]);
});

test("a user story of Taiga appears in OpenProject, its status by the table", async () => {
  const world = new World();
  world.taiga.add(world.garden.right, { subject: "Cut the hedge", status: "Done" }, PERSON);
  await world.run();
  assert.deepEqual(world.titles("openproject"), ["Cut the hedge: Closed"]);
});

test("a changed title and status arrive on the other side, both ways", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.change(left, { subject: "Water all roses" }, PERSON));
  await world.run();
  assert.equal(right.subject, "Water all roses");
  world.later(() => world.taiga.change(right, { status: "Done" }, PERSON));
  await world.run();
  assert.equal(left.status, "Closed");
});

test("the status in one app and the title in the other, changed at the same time, are both kept", async () => {
  const { world, left, right } = await synced();
  world.later(() => {
    world.openproject.change(left, { status: "In progress" }, PERSON);
    world.taiga.change(right, { subject: "Water the red roses" }, PERSON);
  });
  await world.run();
  assert.deepEqual(world.titles("openproject"), ["Water the red roses: In progress"]);
  assert.deepEqual(world.titles("taiga"), ["Water the red roses: In progress"]);
  assert.deepEqual([...world.openproject.comments(left), ...world.taiga.comments(right)], []);
});

for (const [last, first] of [
  ["taiga", "openproject"],
  ["openproject", "taiga"],
]) {
  test(`the later change of one field, made in ${last}, stands in both and the other value is kept`, async () => {
    const { world, left, right } = await synced();
    const items = { openproject: left, taiga: right };
    world.later(() => world[first].change(items[first], { subject: "The first title" }, PERSON));
    world.later(() => world[last].change(items[last], { subject: "The last title" }, PERSON));
    world.later(() => world[first].change(items[first], { status: "In progress" }, PERSON));
    await world.run();
    assert.deepEqual(world.titles("openproject"), ["The last title: In progress"]);
    assert.deepEqual(world.titles("taiga"), ["The last title: In progress"]);
    for (const app of ["openproject", "taiga"]) {
      const comments = world[app].comments(items[app]);
      assert.equal(comments.length, 1);
      assert.match(comments[0], /The first title/);
    }
  });
}

test("a change of the sync starts no further change", async () => {
  const { world, left } = await synced();
  world.later(() => world.openproject.change(left, { status: "On hold" }, PERSON));
  await world.run();
  const { writes } = world;
  assert.equal(await world.run(), 0);
  assert.equal(world.writes, writes);
});

test("a status that shares its counterpart with another one is not pulled back", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.taiga.change(right, { status: "Archived" }, PERSON));
  await world.run();
  await world.run();
  assert.equal(left.status, "Closed");
  assert.equal(right.status, "Archived");
});

test("an equal change on both sides is only remembered", async () => {
  const { world, left, right } = await synced();
  world.later(() => {
    world.openproject.change(left, { subject: "One title" }, PERSON);
    world.taiga.change(right, { subject: "One title" }, PERSON);
  });
  assert.equal(await world.run(), 0);
  world.later(() => world.openproject.change(left, { subject: "Another title" }, PERSON));
  await world.run();
  assert.equal(right.subject, "Another title");
  assert.deepEqual(world.taiga.comments(right), []);
});

test("a change made while the sync was off arrives after it is on again", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.change(left, { subject: "First" }, PERSON));
  world.later(() => world.openproject.change(left, { subject: "Second" }, PERSON));
  world.later(() => world.openproject.add(world.garden.left, { subject: "New meanwhile" }, PERSON));
  await world.run();
  assert.equal(right.subject, "Second");
  assert.deepEqual(world.titles("taiga"), ["Second: New", "New meanwhile: New"]);
});

for (const from of ["openproject", "taiga"]) {
  test(`a restart right after an item of ${from} was created on the other side creates it once`, async () => {
    const world = new World();
    const garden = { openproject: world.garden.left, taiga: world.garden.right };
    const to = from === "taiga" ? "openproject" : "taiga";
    world[from].add(garden[from], { subject: "Only once" }, PERSON);
    const { savePair } = world.state;
    world.state.savePair = async () => {
      throw new Error("the container stopped");
    };
    await assert.rejects(world.run(), /stopped/);
    world.state.savePair = savePair;
    await world.run();
    await world.run();
    assert.deepEqual(world.titles(to), ["Only once: New"]);
  });
}

test("a restart between the comments and the change writes each comment once", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.change(left, { subject: "First" }, PERSON));
  world.later(() => world.taiga.change(right, { subject: "Second" }, PERSON));
  world.failing = ({ app, method, path }) => app === world.openproject && method === "PATCH" && path.includes("work_packages");
  await assert.rejects(world.run(), PublicError);
  world.failing = () => false;
  await world.run();
  assert.equal(left.subject, "Second");
  assert.equal(world.openproject.comments(left).length, 1);
  assert.equal(world.taiga.comments(right).length, 1);
});

test("a title a person changes during the run is not overwritten", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.change(left, { subject: "From the left" }, PERSON));
  const [action] = await world.plan();
  world.later(() => world.taiga.change(right, { subject: "From the right" }, PERSON));
  await assert.rejects(world.rules.apply(action, world.context), PublicError);
  await world.run();
  assert.equal(left.subject, "From the right");
  assert.equal(right.subject, "From the right");
});

test("items in both apps are only reported until the project is confirmed", async () => {
  const fill = (world) => {
    world.openproject.add(world.garden.left, { subject: "Shared" }, PERSON);
    world.openproject.add(world.garden.left, { subject: "Left only" }, PERSON);
    world.taiga.add(world.garden.right, { subject: "Shared", status: "Done" }, PERSON);
    return world;
  };
  const waiting = fill(new World());
  const texts = (await waiting.plan()).map(({ dry_run, text }) => [dry_run, text]);
  assert.deepEqual(texts, [
    [true, "Project garden: join story #101 of OpenProject with story #1 of Taiga; change status of story #1 of Taiga"],
    [true, "Project garden: create story #102 of OpenProject in Taiga"],
  ]);
  assert.equal(waiting.writes, 0);

  const confirmed = fill(new World({ settings: { projects: [{ ...SETTINGS.projects[0], confirmed: true }] } }));
  await confirmed.run();
  assert.equal(confirmed.taiga.items.length, 2);
  assert.equal(confirmed.openproject.items.length, 2);
});

test("only projects that are switched on are read", async () => {
  const world = new World({ settings: { projects: [] } });
  world.openproject.add(world.garden.left, { subject: "Private" }, PERSON);
  assert.equal(await world.run(), 0);
  assert.equal(world.calls.length, 0);
});

test("a project that cannot be read fails alone, as often as the engine tries it", async () => {
  const world = new World({ settings: { projects: [{ openproject: "shed", taiga: "team-shed" }, ...SETTINGS.projects] } });
  world.openproject.add(world.garden.left, { subject: "Water the roses" }, PERSON);
  const [broken, ...rest] = await world.plan();
  assert.deepEqual([broken.key, broken.text], ["project shed", "Project shed cannot be read"]);
  await assert.rejects(world.rules.apply(broken, world.context), (error) => error.status === 404 && error.transient !== false);
  for (const action of rest) {
    await world.rules.apply(action, world.context);
  }
  assert.deepEqual(world.titles("taiga"), ["Water the roses: New"]);
});

test("a dry run writes nothing, neither into an app nor into the state", async () => {
  const world = new World({ settings: { dry_run: true } });
  world.openproject.add(world.garden.left, { subject: "Look only" }, PERSON);
  world.state.set = world.state.savePair = async () => assert.fail("the state was written");
  const actions = await world.plan();
  assert.deepEqual(actions.map(({ text }) => text), ["Project garden: create story #101 of OpenProject in Taiga"]);
  assert.equal(world.writes, 0);
});

test("no text of an action holds a title", async () => {
  const world = new World();
  world.openproject.add(world.garden.left, { subject: "A private title" }, PERSON);
  assert.doesNotMatch(JSON.stringify((await world.plan()).map(({ key, text }) => [key, text])), /private/);
});

test("a notice needs the signature of the app it comes from", () => {
  const { rules, settings } = new World();
  const body = Buffer.from('{"action": "change"}');
  const taiga = (secret) => ({ headers: { "x-taiga-webhook-signature": sign(secret, body) }, body });
  const openproject = (secret) => ({ headers: { "x-op-signature": `sha1=${sign(secret, body)}` }, body });
  assert.equal(rules.notice(taiga("right-key"), settings), true);
  assert.equal(rules.notice(openproject("left-secret"), settings), true);
  assert.equal(rules.notice(taiga("left-secret"), settings), false);
  assert.equal(rules.notice(openproject("right-key"), settings), false);
  assert.equal(rules.notice({ headers: { "x-op-signature": "none=" }, body }, settings), false);
  assert.equal(rules.notice({ headers: {}, body }, settings), false);
});

test("settings without an access or with a project named twice are refused", () => {
  const { rules } = new World();
  assert.doesNotThrow(() => rules.check(SETTINGS));
  assert.throws(() => rules.check({ ...SETTINGS, taiga: { ...SETTINGS.taiga, token: "" } }), /taiga\.token/);
  const twice = [SETTINGS.projects[0], { ...SETTINGS.projects[0], openproject: "other" }];
  assert.throws(() => rules.check({ ...SETTINGS, projects: twice }), /taiga/);
  assert.throws(() => rules.check({ ...SETTINGS, projects: [{ openproject: "garden" }] }), /taiga/);
});

function madeAnew(world, app, place) {
  const { slug, identifier, is_private, members, public: open } = world.garden[place];
  world[app].projects = [];
  world[app].items = [];
  world.garden[place] = world.later(() => world[app].addProject(slug ?? identifier, { is_private, members, public: open }));
}

for (const [app, place, other] of [
  ["taiga", "right", "openproject"],
  ["openproject", "left", "taiga"],
]) {
  test(`a project of ${app} that was made anew gets the items of ${other} again and closes none of them`, async () => {
    const { world } = await synced();
    madeAnew(world, app, place);
    await world.settle();
    assert.deepEqual(world.titles(other), ["Water the roses: New"]);
    assert.deepEqual(world.titles(app), ["Water the roses: New"]);
    assert.deepEqual(world[other].comments(world[other].items[0]), []);
  });
}

test("another project of Taiga in the settings closes nothing, and a way back doubles nothing", async () => {
  const { world, left, right } = await synced();
  const former = world.settings.projects;
  const { is_private, members } = world.garden.right;
  const rose = world.taiga.addProject("team-rose", { is_private, members });
  world.settings.projects = [{ openproject: "garden", taiga: "team-rose", confirmed: true }];
  await world.settle();
  const [, second] = world.taiga.items;
  assert.deepEqual([left.status, right.status, second.project], ["New", "New", rose.id]);

  world.settings.projects = [{ ...former[0], confirmed: true }];
  world.later(() => world.openproject.change(left, { subject: "Water all roses" }, PERSON));
  world.later(() => world.taiga.change(right, { subject: "Water all roses" }, PERSON));
  await world.settle();
  assert.deepEqual([world.openproject.items.length, world.taiga.items.length], [1, 2]);
});

async function three(settings = {}) {
  const world = new World({ settings });
  for (const subject of ["Water the roses", "Weekly check", "Weekly check"]) {
    world.openproject.add(world.garden.left, { subject }, PERSON);
  }
  await world.settle();
  return world;
}

function useRose(world) {
  const { is_private, members } = world.garden.right;
  const rose = world.taiga.addProject("team-rose", { is_private, members });
  world.taiga.add(rose, { subject: "Plant a rose" }, PERSON);
  world.settings.projects = [{ openproject: "garden", taiga: "team-rose" }];
}

const amount = ({ openproject, taiga }) => [openproject.items.length, taiga.items.length];

test("a preview of another project of Taiga changes nothing for the way back", async () => {
  const world = await three();
  const { projects } = world.settings;
  useRose(world);
  await world.settle();
  assert.deepEqual(amount(world), [3, 4]);

  world.settings.projects = projects;
  const [left] = world.openproject.items;
  world.later(() => world.openproject.change(left, { subject: "Water all roses" }, PERSON));
  await world.settle();
  assert.deepEqual(amount(world), [3, 4]);
  assert.equal(world.taiga.items[0].subject, "Water all roses");
});

test("after another project of OpenProject the way back waits for its confirmation", async () => {
  const world = await three();
  const { projects } = world.settings;
  const { members, public: open } = world.garden.left;
  world.openproject.addProject("shed", { public: open, members });
  world.settings.projects = [{ openproject: "shed", taiga: "team-garden" }];
  await world.settle();
  assert.deepEqual(amount(world), [6, 3]);

  world.settings.projects = projects;
  await world.settle();
  assert.deepEqual(amount(world), [6, 3]);
});

test("a run that breaks off while it forgets pairs doubles nothing on the way back", async () => {
  const world = await three();
  const { projects } = world.settings;
  useRose(world);
  world.settings.projects[0].confirmed = true;
  const { dropPair } = world.state;
  world.state.dropPair = async (...pair) => {
    await dropPair.apply(world.state, pair);
    throw new Error("stopped");
  };
  await assert.rejects(world.run(), /stopped/);
  world.state.dropPair = dropPair;
  world.settings.projects = projects;
  await world.settle();
  assert.deepEqual(amount(world), [3, 4]);
});

test("a time of creation that is written in another way is the same project", async () => {
  const world = await three({ projects: [{ ...SETTINGS.projects[0], confirmed: true }] });
  const { left, right } = world.garden;
  left.createdAt = left.createdAt.replace(".000Z", "Z");
  right.created_date = right.created_date.replace(".000Z", "+00:00");
  world.later(() => world.openproject.change(world.openproject.items[0], { subject: "Water all roses" }, PERSON));
  await world.settle();
  assert.deepEqual(amount(world), [3, 3]);
  assert.equal(world.taiga.items[0].subject, "Water all roses");
});

test("a dry run forgets no pair", async () => {
  const { world } = await synced();
  const before = await world.state.pairs("story");
  madeAnew(world, "taiga", "right");
  world.settings.dry_run = true;
  const [action] = await world.plan();
  assert.match(action.text, /create story .* in Taiga/);
  assert.deepEqual(await world.state.pairs("story"), before);
});
