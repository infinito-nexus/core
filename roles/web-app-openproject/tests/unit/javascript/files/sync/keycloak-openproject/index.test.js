"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PERSON, PublicError, SETTINGS, World } = require("./_world");

const DAY = 24 * 60;

async function begun(options) {
  const world = new World(options);
  assert.deepEqual(await world.round(), []);
  world.later();
  return world;
}

const lock = (account) => Object.assign(account, { enabled: false });
const open = (account) => Object.assign(account, { enabled: true });

test("the accounts that are there at the start get no list, locked or not", async () => {
  const world = await begun();
  await world.round();
  assert.deepEqual(world.lists, []);
});

test("a new account gives one list for the start, with its name put in", async () => {
  const world = await begun();
  world.keycloak.add("carl");
  await world.round();
  await world.round();
  assert.deepEqual(world.lists, [["Start of carl", ["Give carl a key", "Show the workplace"]]]);
});

const HOUR = 60 * 60_000;

test("a new account gives its list also when the clock of Keycloak is behind", async () => {
  const world = await begun();
  const { clock } = world.keycloak;
  world.keycloak.clock = () => clock() - HOUR;
  world.keycloak.add("carl");
  await world.round();
  assert.deepEqual(world.titles, ["Start of carl"]);
});

test("the accounts that are there at the start get no list also when the clock of Keycloak is ahead", async () => {
  const world = new World();
  world.keycloak.accounts.forEach((account) => Object.assign(account, { createdTimestamp: account.createdTimestamp + HOUR }));
  assert.deepEqual(await world.round(), []);
  world.later();
  await world.round();
  assert.deepEqual(world.lists, []);
});

test("a memory of the former version still tells who was there, and is told by number from then on", async () => {
  const world = new World();
  await world.state.set("accounts", { from: world.now.getTime(), locked: ["account-2"] });
  world.later();
  ["carl", "dora", "emil", "fred"].forEach((name) => world.keycloak.add(name));
  await world.round();
  assert.deepEqual(world.titles, ["Start of carl", "Start of dora", "Start of emil"]);
  const { clock } = world.keycloak;
  world.keycloak.clock = () => clock() - 48 * HOUR;
  world.keycloak.add("gina");
  world.later(() => {}, DAY);
  await world.round();
  assert.deepEqual(world.titles.slice(3).toSorted(), ["Start of fred", "Start of gina"]);
});

test("a locked account gives one list for the hand-over", async () => {
  const world = await begun();
  lock(world.keycloak.accounts[0]);
  await world.round();
  await world.round();
  assert.deepEqual(world.lists, [["Hand-over of anna", ["Take the key of anna back", "Pass the open work on"]]]);
});

test("nothing but the name of the account goes to OpenProject", async () => {
  const world = await begun();
  lock(world.keycloak.add("carl"));
  lock(world.keycloak.accounts[0]);
  await world.round();
  const sent = JSON.stringify(world.calls.filter(({ app, method }) => app === world.openproject && method !== "GET").map(({ json }) => json));
  assert.match(sent, /carl/);
  assert.doesNotMatch(sent, /example\.org|Given|Family|account-/);
});

test("an account that is locked from its start gives the list for the start alone", async () => {
  const world = await begun();
  const carl = world.keycloak.add("carl", { enabled: false });
  await world.round();
  await world.round();
  assert.deepEqual(world.titles, ["Start of carl"]);
  open(carl);
  await world.round();
  lock(carl);
  await world.round();
  assert.deepEqual(world.titles, ["Start of carl", "Hand-over of carl"]);
});

test("an account that was locked before the sync gives a list when it is locked anew", async () => {
  const world = await begun();
  const [, bert] = world.keycloak.accounts;
  open(bert);
  await world.round();
  assert.deepEqual(world.lists, []);
  lock(bert);
  await world.round();
  assert.deepEqual(world.titles, ["Hand-over of bert"]);
});

test("a second lock goes on with the open list, and makes a new one when it is closed", async () => {
  const world = await begun();
  const [anna] = world.keycloak.accounts;
  const again = async () => {
    open(anna);
    await world.round();
    lock(anna);
    await world.round();
  };
  await again();
  await again();
  assert.deepEqual(world.titles, ["Hand-over of anna"]);
  world.openproject.change(world.openproject.items[0], { status: "Closed" }, PERSON);
  await again();
  assert.deepEqual(world.titles, ["Hand-over of anna", "Hand-over of anna"]);
});

test("an account that is gone gives no list, and one that comes back with a new id does not trip over its open list", async () => {
  const world = await begun();
  const carl = world.keycloak.add("carl");
  await world.round();
  world.keycloak.delete(carl);
  assert.deepEqual(await world.round(), []);
  world.later();
  world.keycloak.add("carl");
  assert.deepEqual(await world.round(), []);
  assert.deepEqual(world.titles, ["Start of carl"]);
  assert.deepEqual((await world.state.pairs("start")).map(({ left }) => left), ["account-4"]);
});

test("the names below ignore get no list", async () => {
  const world = await begun();
  lock(world.keycloak.add("robot"));
  await world.round();
  assert.deepEqual(world.lists, []);
});

test("a flood is held back for a day, says so once, and what is locked goes first", async () => {
  const world = await begun();
  ["carl", "dora", "emil"].forEach((name) => world.keycloak.add(name));
  world.later();
  world.keycloak.add("fred");
  lock(world.keycloak.accounts[0]);
  const [problem, ...rest] = await world.round();
  assert.match(problem, /More than 3 accounts/);
  assert.deepEqual(rest, []);
  assert.deepEqual(world.titles, ["Hand-over of anna", "Start of carl", "Start of dora"]);
  assert.deepEqual((await world.plan()).map(({ key }) => key), ["flood"]);
  world.later(() => {}, DAY);
  assert.deepEqual(await world.round(), []);
  assert.deepEqual(world.titles.slice(3), ["Start of emil", "Start of fred"]);
});

test("only a list that was made counts for the limit of the day", async () => {
  const world = await begun();
  const [anna] = world.keycloak.accounts;
  for (let round = 0; round < 5; round += 1) {
    lock(anna);
    await world.round();
    open(anna);
    await world.round();
  }
  world.keycloak.add("carl");
  world.keycloak.add("dora");
  assert.deepEqual(await world.round(), []);
  assert.deepEqual(world.titles, ["Hand-over of anna", "Start of carl", "Start of dora"]);
});

test("nothing is written while others than the group could read it, and it is made up for later", async () => {
  const world = await begun();
  world.project.members.push("users/3");
  world.keycloak.add("carl");
  assert.match((await world.round()).join(), /members that do not belong to the group Care/);
  assert.deepEqual(world.lists, []);
  const [{ revision }] = await world.plan();
  world.later(() => {}, DAY);
  assert.notEqual((await world.plan())[0].revision, revision);
  world.project.members.pop();
  await world.round();
  assert.deepEqual(world.titles, ["Start of carl"]);
});

test("a problem fails at once and is not tried again", async () => {
  const world = new World({ public: true });
  const [action] = await world.plan();
  await assert.rejects(world.rules.apply(action, world.context), (error) => error instanceof PublicError && error.transient === false);
});

test("a run that ended in the middle of a list finishes it and makes no second one", async () => {
  const world = await begun();
  world.keycloak.add("carl");
  let left = 2;
  world.failing = ({ app, method }) => {
    left -= app === world.openproject && method === "POST" ? 1 : 0;
    return left < 0;
  };
  assert.equal((await world.round()).length, 1);
  world.failing = () => false;
  await world.round();
  assert.deepEqual(world.lists, [["Start of carl", ["Give carl a key", "Show the workplace"]]]);
});

test("no text, key or problem of an action holds the name of an account", async () => {
  const world = await begun();
  ["carl", "dora", "emil", "fred"].forEach((name) => world.keycloak.add(name));
  lock(world.keycloak.accounts[0]);
  const shown = JSON.stringify((await world.plan()).map(({ key, revision, text, problem }) => [key, revision, text, problem]));
  assert.match(shown, /account-3/);
  assert.doesNotMatch(shown, /anna|carl|dora|emil|fred/);
});

test("a preview says how many accounts the sync would leave without a list", async () => {
  const world = new World({ settings: { dry_run: true } });
  const [{ text, dry_run: shown }, ...rest] = await world.plan();
  assert.deepEqual([text, shown, rest], ["Leave the 2 accounts that are there without a list, 1 of them locked", true, []]);
});

test("settings that would make no list, or lists nobody can tell apart, are refused at the start", () => {
  const { rules } = new World();
  const refuses = (changes, expected) => assert.throws(() => rules.check({ ...SETTINGS, ...changes }), expected);
  refuses({ group: "" }, /Missing settings: group/);
  refuses({ limit_per_day: 0 }, /limit_per_day/);
  refuses({ lists: { ...SETTINGS.lists, start: { title: "Start", tasks: ["One"] } } }, /The list start needs a title/);
  refuses({ lists: { ...SETTINGS.lists, end: { title: "End of {account}", tasks: [] } } }, /The list end needs/);
  rules.check(SETTINGS);
});
