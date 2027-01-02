"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");

const { DID, OTHER, PublicError, SETTINGS, World, link, record, uri } = require("./_world");

const MEMORY = join(__dirname, "../../../../python/files/fixtures/bridge/memory.json");
const said = (world, text) => world.logged.some((line) => line.includes(text));

async function mirroring(...keys) {
  const world = new World();
  keys.forEach((key) => world.pds.put(key));
  await world.run();
  world.written();
  return world;
}

test("what is new is created, what changed is updated, what is gone is deleted, the rest stays", async () => {
  const world = await mirroring("same", "changed", "gone");
  world.pds.put("changed", record({ name: "Renamed" }));
  world.pds.remove("gone");
  world.pds.put("new");
  const actions = await world.plan();
  assert.deepEqual(actions.map(({ do: work, key, id }) => [work, key, id]), [
    ["update", uri("changed"), "102"],
    ["create", uri("new"), undefined],
    ["remove", uri("gone"), "103"],
  ]);
});

test("an event lives and dies with its record", async () => {
  const world = await mirroring("a");
  assert.deepEqual(await world.mirrored(), { [uri("a")]: ["101", "c1"] });
  assert.equal(world.mobilizon.events.get("101").title, "Beaver meetup");

  world.pds.put("a", record({ name: "Renamed" }));
  assert.equal(await world.run(), 1);
  assert.deepEqual(world.written(), ["updateEvent"]);
  assert.equal(world.mobilizon.events.get("101").title, "Renamed");
  assert.deepEqual(await world.mirrored(), { [uri("a")]: ["101", "c2"] });

  world.pds.remove("a");
  assert.equal(await world.run(), 1);
  assert.deepEqual([world.mobilizon.events.size, await world.mirrored()], [0, {}]);
});

test("an unchanged PDS is asked for its repositories alone, and nobody signs in", async () => {
  const world = await mirroring("a");
  world.calls = [];
  assert.equal(await world.run(), 0);
  assert.deepEqual(world.calls.map(({ path }) => path), ["/xrpc/com.atproto.sync.listRepos"]);
});

test("a deactivated repository is left alone", async () => {
  const world = await mirroring("a");
  world.pds.remove("a");
  world.pds.repositories.get(DID).active = false;
  assert.equal(await world.run(), 0);
  assert.equal(world.mobilizon.events.size, 1);
});

test("a record that cannot be translated is logged, not mirrored, and read only once", async () => {
  const world = new World();
  world.pds.put("a", record({ startsAt: null }));
  assert.equal(await world.run(), 0);
  assert.ok(said(world, `${uri("a")}: not mirrored: startsAt is missing`));
  assert.deepEqual([world.mobilizon.events.size, await world.revision()], [0, "r1"]);
});

test("fields without a counterpart are logged by name", async () => {
  const world = new World();
  world.pds.put("a", record({ rsvpExpected: true }));
  await world.run();
  assert.ok(said(world, "without a Mobilizon counterpart: createdAt, rsvpExpected"));
});

test("a failed change keeps the revision open and what was mirrored already", async () => {
  const world = new World();
  world.pds.put("a");
  world.pds.put("b", record({ name: "Second" }));
  world.pds.put("c", record(), OTHER);
  world.failing = ({ json }) => json?.variables?.title === "Second";
  await world.tryRun();
  assert.match(world.fault.message, /answered 502/);
  assert.deepEqual(Object.keys(await world.mirrored()), [uri("a"), uri("c", OTHER)]);
  assert.deepEqual([await world.revision(), await world.revision(OTHER)], [undefined, "r3"]);

  world.failing = () => false;
  world.written();
  assert.equal(await world.run(), 1);
  assert.deepEqual(world.written(), ["createEvent"]);
  assert.equal(await world.revision(), "r2");
});

test("a run stops before the first change while Mobilizon refuses the sign-in", async () => {
  const world = new World({ settings: { password: "wrong" } });
  world.pds.put("a");
  await assert.rejects(world.run(), /Mobilizon answered/);
  assert.equal(await world.revision(), undefined);
});

test("an event deleted in Mobilizon comes back with the next change and is forgotten with its record", async () => {
  const world = await mirroring("a", "b");
  world.mobilizon.events.clear();
  world.pds.put("a", record({ name: "Renamed" }));
  world.pds.remove("b");
  assert.equal(await world.run(), 2);
  assert.deepEqual([...world.mobilizon.events.values()].map(({ title }) => title), ["Renamed"]);
  assert.deepEqual(await world.mirrored(), { [uri("a")]: ["103", "c3"] });
  assert.ok(said(world, `${uri("b")}: mirrored event 102 is already gone`));
});

test("a value Mobilizon refuses is logged and stops neither its repository nor another event", async () => {
  const world = new World();
  world.pds.put("a", record({ name: "x" }));
  world.pds.put("b");
  await world.run();
  assert.ok(said(world, `${uri("a")}: not mirrored: Mobilizon answered: title should be at least 3 character(s)`));
  assert.deepEqual([Object.keys(await world.mirrored()), await world.revision()], [[uri("b")], "r2"]);
});

test("a run that ends between the event and its pair creates no second event", async () => {
  const world = new World();
  world.pds.put("a");
  const { savePair } = world.state;
  world.state.savePair = async () => {
    throw new Error("the engine stopped");
  };
  await assert.rejects(world.run(), /the engine stopped/);
  world.state.savePair = savePair;
  world.pds.put("a", record({ name: "Renamed" }));
  await world.run();
  assert.deepEqual([...world.mobilizon.events.values()].map(({ title }) => title), ["Renamed"]);
  assert.deepEqual(await world.mirrored(), { [uri("a")]: ["101", "c2"] });
});

test("the link of another event inside a text takes no event over", async () => {
  const world = await mirroring();
  world.pds.put("thief", record({ description: `<p><a href="${link("a")}">`, uris: [{ uri: link("a") }] }), OTHER);
  await world.run();
  world.pds.put("a", record({ name: "Mine" }));
  const lost = (await world.state.pairs("event"))[0];
  await world.state.dropPair("event", lost.left);
  await world.run();
  assert.deepEqual([...world.mobilizon.events.values()].map(({ title }) => title), ["Beaver meetup", "Mine"]);
});

test("a Mobilizon that starts anew with its numbers gets every changed event once", async () => {
  const world = await mirroring("a", "b");
  world.mobilizon.events.clear();
  world.mobilizon.last = 100;
  world.pds.put("b", record({ name: "Second" }));
  await world.run();
  assert.deepEqual(await world.mirrored(), { [uri("b")]: ["101", "c3"] });
});

for (const [words, again, events, mirrored] of [
  ["a record that is gone takes no event with it", [], [["101", "Second"]], { [uri("b")]: ["101", "c4"] }],
  ["a changed record overwrites no event", ["a"], [["101", "Second"], ["102", "First"]], { [uri("b")]: ["101", "c4"], [uri("a")]: ["102", "c5"] }],
]) {
  test(`${words} that has got its number since`, async () => {
    const world = await mirroring("a", "b");
    Object.assign(world.mobilizon, { events: new Map(), last: 100 });
    world.pds.remove("a");
    world.pds.put("b", record({ name: "Second" }));
    again.forEach((key) => world.pds.put(key, record({ name: "First" })));
    await world.run();
    assert.deepEqual([...world.mobilizon.events].map(([id, { title }]) => [id, title]), events);
    assert.deepEqual(await world.mirrored(), mirrored);
  });
}

test("the sync goes on where the former bridge stopped", async () => {
  const { pairs } = JSON.parse(readFileSync(MEMORY, "utf8"));
  const world = new World();
  for (const { kind, ...pair } of pairs) {
    await world.state.savePair(kind, pair);
  }
  world.pds.put("one");
  world.pds.put("two");
  world.pds.put("one", record(), OTHER);
  ["one", "two", "three"].forEach((title) => world.mobilizon.add({ title }));

  assert.equal(await world.run(), 0);
  assert.deepEqual(world.written(), []);
  assert.equal(await world.revision(OTHER), "r3");

  world.pds.put("two", record({ name: "Renamed" }));
  await world.run();
  assert.deepEqual(world.written(), ["updateEvent"]);
  assert.deepEqual([...world.mobilizon.events].map(([id, { title }]) => [id, title]), [
    ["101", "one"],
    ["102", "Renamed"],
    ["103", "three"],
  ]);
});

test("a dry run names the changes and signs in nowhere", async () => {
  const world = new World({ settings: { dry_run: true } });
  world.pds.put("a");
  assert.deepEqual((await world.plan()).map(({ text }) => text), [`Create an event for ${uri("a")}`]);
  assert.equal(world.calls.some(({ app }) => app === world.mobilizon), false);
});

test("an event that failed too often gets another try with a new version and on the next day", async () => {
  const world = new World();
  world.pds.put("a");
  const revision = async () => (await world.plan())[0].revision;
  const first = await revision();
  assert.equal(await revision(), first);
  const tomorrow = await world.later(revision, 24 * 60);
  assert.notEqual(tomorrow, first);
  world.pds.put("a");
  assert.notEqual(await revision(), tomorrow);
});

test("complete settings are taken, missing and invalid ones stop the sync", () => {
  const { rules } = new World();
  rules.check(SETTINGS);
  for (const key of ["pds_url", "appview_url", "mobilizon_url", "email", "password", "interval_seconds"]) {
    assert.throws(() => rules.check({ ...SETTINGS, [key]: undefined }), PublicError, key);
  }
  for (const interval of [0, "soon"]) {
    assert.throws(() => rules.check({ ...SETTINGS, interval_seconds: interval }), PublicError, String(interval));
  }
  for (const key of ["pds_url", "appview_url", "mobilizon_url"]) {
    assert.throws(() => rules.check({ ...SETTINGS, [key]: "file:///etc/passwd" }), PublicError, key);
  }
});
