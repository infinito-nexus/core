"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { route } = require("./_posts");
const { ACCOUNTS, World, answered } = require("./_world");

const [X, LINKEDIN] = ACCOUNTS;
const REJECTED = { status: "failed", error_retryable: false, error_http_status: 400, delivery: { terminal_reason: "provider_rejected" } };
const UNAVAILABLE = { status: "failed", error_retryable: false, error_http_status: 503, delivery: {} };

const commercial = (...accounts) => ({ name: "Commercial", accounts: accounts.map(({ id, platform }) => ({ social_account_id: id, platform })) });
const ofSet = () => route({ targets: { social_set: "Commercial" } });
const toX = (changes) => route({ targets: { accounts: ["x-press"] }, ...changes });
const queue = (world) => world.database.items.map(({ source_url, network }) => `${source_url.split("/").at(-1)} ${network}`);

async function submitted(routes = [toX()]) {
  const world = new World(routes).started().post(101);
  await world.runs(2);
  return world;
}

test("a new route forwards nothing that is there already", async () => {
  const world = new World().post(100).post(101);
  await world.runs(3);
  assert.deepEqual([queue(world), world.database.cursors.get("press").cursor], [[], "101"]);
  assert.ok(world.calls.every(({ method }) => method === "GET"), "OpenPost is only asked");
  world.post(102);
  await world.run();
  assert.deepEqual(queue(world), ["102 x", "102 linkedin"]);
});

test("a route without a mode leaves a new post as a draft without a date", async () => {
  const world = new World([route({ mode: undefined })]).post(100);
  await world.run();
  world.post(101);
  await world.runs(2);
  assert.deepEqual(world.states(), ["drafted", "drafted"]);
  assert.deepEqual(world.desk.published(), []);
  assert.ok([...world.desk.publications.values()].every((publication) => !("scheduled_at" in publication)));
});

test("every new post waits once per account, a post its author holds back does not", async () => {
  const world = new World().started().post(101).post(102, { tags: [{ name: "nocrosspost" }] });
  await world.run();
  assert.deepEqual([queue(world), world.database.cursors.get("press").cursor], [["101 x", "101 linkedin"], "102"]);
});

test("a run that is repeated queues nothing twice", async () => {
  const world = new World().started().post(101);
  await world.run();
  world.database.cursors.get("press").cursor = "100";
  await world.run();
  assert.deepEqual(queue(world), ["101 x", "101 linkedin"]);
});

test("a post for a network that cannot take it is not queued", async () => {
  const world = new World([route({ targets: { accounts: ["pixelfed-press"] } })]).started().post(101);
  world.desk.accounts = [{ id: "acc-px", slug: "pixelfed-press", platform: "pixelfed" }];
  await world.run();
  assert.deepEqual([queue(world), world.database.cursors.get("press").cursor], [[], "101"]);
});

test("a route that follows another account now starts there anew", async () => {
  const world = new World().started().post(101);
  world.settings.routes = [route({ source: { ...route().source, account: "newsroom" } })];
  await world.run();
  assert.deepEqual([queue(world), world.database.cursors.get("press")], [[], { source: "mastodon https://microblog.example newsroom", cursor: "101" }]);
});

test("a route without any account pauses, the other one goes on", async () => {
  const world = new World([toX(), route({ name: "lost", targets: { accounts: ["myspace-press"] } })]).started().post(101);
  assert.match((await world.run())["route lost"], /accounts myspace-press are not connected/);
  assert.deepEqual([queue(world), world.database.cursors.get("lost").cursor], [["101 x"], "100"]);
});

test("a route starts only when all of its accounts are there", async () => {
  const world = new World([route({ targets: { accounts: ["x-press", "myspace-press"] } })]).post(100);
  assert.match((await world.run())["route press"], /accounts myspace-press are not connected/);
  assert.equal(world.database.cursors.size, 0);
  world.desk.accounts.push({ id: "acc-ms", slug: "myspace-press", platform: "mastodon" });
  await world.run();
  assert.equal(world.database.cursors.get("press").cursor, "100");
});

test("an account that is disconnected later does not stop the other network", async () => {
  const world = new World().started().post(101);
  world.desk.accounts = [X];
  const outcome = await world.run();
  assert.match(outcome["targets of route press"], /goes on with its other targets: accounts linkedin-press are not connected/);
  assert.deepEqual([outcome["route press"], queue(world)], ["done", ["101 x"]]);
});

test("a social set starts with the accounts it has, and pauses while it has none", async () => {
  const world = new World([ofSet()]).post(100);
  world.desk.sets = [commercial()];
  assert.match((await world.run())["route press"], /holds no connected account/);
  world.desk.sets = [commercial(X)];
  await world.run();
  world.post(101);
  world.desk.sets = [commercial()];
  await world.run();
  assert.deepEqual([queue(world), world.database.cursors.get("press").cursor], [[], "100"]);
  world.desk.sets = [commercial(X)];
  await world.run();
  assert.deepEqual(queue(world), ["101 x"]);
});

test("a post waits for its account, the post for the other account goes out", async () => {
  const world = new World().started().post(101);
  await world.run();
  world.desk.accounts = [X];
  await world.run();
  assert.deepEqual([world.states(), world.database.items[1].last_error], [["submitted", "pending"], "accounts linkedin-press are not connected"]);
  world.desk.accounts = [X, LINKEDIN];
  world.minutes += 1;
  await world.run();
  assert.deepEqual(world.states(), ["submitted", "submitted"]);
});

test("a post for an account an editor took out of the set ends at once", async () => {
  const world = new World([ofSet()]).started().post(101);
  world.desk.sets = [commercial(X, LINKEDIN)];
  await world.run();
  world.desk.sets = [commercial(X)];
  await world.run();
  assert.deepEqual([world.states(), world.database.items[1].last_error], [["submitted", "dead_lettered"], "the target account left the route"]);
});

test("a post waits while its whole set is empty", async () => {
  const world = new World([ofSet()]).started().post(101);
  world.desk.sets = [commercial(X)];
  await world.run();
  world.desk.sets = [commercial()];
  await world.run();
  assert.deepEqual([world.states(), world.database.items[0].attempts], [["pending"], 1]);
});

test("a post whose route is gone ends without a delivery and is reported", async () => {
  const world = new World([toX()]).started().post(101);
  await world.run();
  world.settings.routes = [];
  await world.runs(3);
  assert.deepEqual([world.states(), world.desk.publications.size, world.mails.length], [["dead_lettered"], 0, 1]);
  assert.match(world.mails[0].message, /the route was removed$/);
});

test("a source that is down pauses its route only", async () => {
  const world = new World([toX(), toX({ name: "other", source: { ...route().source, base_url: "https://down.example" } })]).started().post(101);
  world.failing = ({ origin }) => (origin === "https://down.example" ? answered(503) : null);
  const outcome = await world.run();
  assert.deepEqual([outcome["route other"], outcome["route press"]], ["answered 503", "done"]);
});

test("a waiting post loses no try while its source refuses the token", async () => {
  const world = new World([toX()]).started().post(101);
  await world.run();
  world.failing = ({ origin }) => (origin === "https://microblog.example" ? answered(401) : null);
  const outcomes = await world.runs(9);
  assert.ok(outcomes.every((outcome) => outcome["post 1"] === "waiting"));
  assert.deepEqual([world.states(), world.database.items[0].attempts], [["pending"], 0]);
  world.failing = () => null;
  await world.run();
  assert.deepEqual([world.states(), world.desk.published()], [["submitted"], ["pub-1"]]);
});

test("a published post is done", async () => {
  const world = await submitted();
  world.desk.outcome({ status: "published" });
  await world.runs(2);
  assert.deepEqual([world.states(), world.mails], [["published"], []]);
});

test("a rejection keeps the reason of the network and is reported once", async () => {
  const world = await submitted();
  world.desk.outcome(REJECTED);
  await world.runs(4);
  assert.deepEqual([world.states(), world.database.items[0].last_error, world.database.items[0].notified], [["failed"], "provider_rejected (HTTP 400)", true]);
  assert.equal(world.mails.length, 1);
  assert.deepEqual([world.mails[0].tries, world.mails[0].transient], [2, false]);
  assert.equal(
    world.mails[0].message,
    "route press: https://microblog.example/@press/101 did not reach x (account acc-x), failed: provider_rejected (HTTP 400)",
  );
  assert.deepEqual(await world.run(), {});
});

test("a network that was unavailable gets the post again under a new key, until the tries are spent", async () => {
  const world = await submitted();
  world.desk.outcome(UNAVAILABLE);
  await world.run();
  const [row] = world.database.items;
  assert.deepEqual([row.state, row.resends, row.attempts, row.publication_id], ["pending", 1, 2, ""]);
  world.minutes += 60;
  await world.run();
  assert.equal(world.desk.keys[1], `${world.desk.keys[0]}-r1`);
  world.desk.outcome(UNAVAILABLE);
  await world.run();
  assert.deepEqual([row.state, world.desk.keys.length], ["dead_lettered", 2]);
});

test("a draft waits for its editor and closes with what the editor does", async () => {
  const world = await submitted([toX({ mode: "review" })]);
  assert.deepEqual(await world.run(), {});
  assert.deepEqual(world.states(), ["drafted"]);
  world.desk.outcome({ status: "published" });
  await world.run();
  assert.deepEqual(world.states(), ["published"]);
});

test("a draft its editor deleted is not asked for again", async () => {
  const world = await submitted([toX({ mode: "review" })]);
  world.desk.publications.clear();
  await world.run();
  assert.deepEqual([world.states(), await world.run(), world.mails], [["discarded"], {}, []]);
});

test("OpenPost not telling about one publication leaves that post open", async () => {
  const world = await submitted();
  world.failing = ({ path }) => (path.endsWith("/publications/pub-1") ? answered(503) : null);
  assert.equal((await world.run())["post 1"], "answered 503");
  assert.deepEqual(world.states(), ["submitted"]);
});

test("a post closes once OpenPost tells about it again, also when asking had been given up", async () => {
  const world = await submitted();
  world.failing = ({ path }) => (path.endsWith("/publications/pub-1") ? answered(403) : null);
  await world.runs(2);
  assert.deepEqual([world.states(), world.mails.length], [["submitted"], 1]);
  world.failing = () => null;
  world.desk.outcome({ status: "published" });
  await world.run();
  assert.deepEqual(world.states(), ["published"]);
});

test("nothing is read or published while the sidecar holds its lock", async () => {
  const world = new World().started().post(101);
  world.database.held = false;
  await assert.rejects(world.run(), /still holds its lock/);
  assert.deepEqual([world.calls, queue(world)], [[], []]);
  world.database.held = true;
  await world.run();
  assert.equal(queue(world).length, 2);
});

test("every run closes its connection, also one that failed", async () => {
  const world = await submitted();
  world.failing = ({ path }) => (path.endsWith("/accounts") ? answered(503) : null);
  await assert.rejects(world.run(), /answered 503/);
  assert.equal(world.database.open, 0);
});

test("a plan alone changes nothing", async () => {
  const world = new World().started().post(101);
  const { context, rules, settings } = world;
  const planned = rules.plan(await rules.read(context), settings);
  await rules.release(context);
  assert.deepEqual(planned.map(({ key, text }) => [key, text]), [["route press", "Queue 2 delivery(ies) of 1 new post(s) for route press"]]);
  assert.deepEqual([queue(world), world.database.cursors.get("press").cursor], [[], "100"]);
});

test("the deploy refuses a route whose account is missing and names it", async () => {
  const world = new World([route({ targets: { accounts: ["myspace-press"] } })]);
  await assert.rejects(world.rules.verify(world.settings), /^Error: route 'press': targets: accounts myspace-press are not connected$/);
  assert.equal(world.database.open, 0);
});

test("the deploy goes on with a set its editors emptied", async () => {
  const world = new World([ofSet()]);
  world.desk.sets = [commercial()];
  await world.rules.verify(world.settings);
});

test("the deploy goes on with a set that holds a network the crossposter cannot serve", async () => {
  const world = new World([ofSet()]);
  world.desk.sets = [commercial(X, { id: "acc-dc", platform: "discord" })];
  await world.rules.verify(world.settings);
});

test("the deploy refuses an account without text rules and a set that does not exist", async () => {
  const world = new World([route({ targets: { accounts: ["discord-press"] } })]);
  world.desk.accounts = [{ id: "acc-dc", slug: "discord-press", platform: "discord" }];
  await assert.rejects(world.rules.verify(world.settings), /no text rules for discord/);
  world.settings.routes = [ofSet()];
  await assert.rejects(world.rules.verify(world.settings), /social set 'Commercial' does not exist/);
});

test("the deploy refuses an invalid route before it asks anybody", async () => {
  const world = new World([route({ mode: "yolo" })]);
  await assert.rejects(world.rules.verify(world.settings), /route 'press': mode: /);
  assert.throws(() => world.rules.check(world.settings), /route 'press': mode: /);
  assert.deepEqual(world.calls, []);
});
