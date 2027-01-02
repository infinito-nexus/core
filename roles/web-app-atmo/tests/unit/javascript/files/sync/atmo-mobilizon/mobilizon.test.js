"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { mobilizon } = require("../../../../../../files/javascript/sync/atmo-mobilizon/mobilizon");
const { PublicError, SETTINGS, World } = require("./_world");

async function signedIn() {
  const world = new World();
  return { world, session: await mobilizon(world.helpers, SETTINGS) };
}

test("the sign-in gives the token and the profile every change is sent with", async () => {
  const { world, session } = await signedIn();
  assert.equal(await session.create({ title: "Meetup" }), "101");
  const [login, profile, create] = world.calls;
  assert.equal(login.path, "/api");
  assert.deepEqual(login.json.variables, { email: "atmo-bridge@example.org", password: "pw" });
  assert.deepEqual([login.headers, create.headers], [{}, { Authorization: "Bearer tok" }]);
  assert.match(profile.json.query, /loggedPerson/);
  assert.equal(create.json.variables.organizerActorId, "42");
  assert.match(create.json.query, /createEvent\(organizerActorId: \$organizerActorId, title: \$title/);
});

test("a wrong password stops the sign-in", async () => {
  const world = new World();
  await assert.rejects(mobilizon(world.helpers, { ...SETTINGS, password: "wrong" }), /Mobilizon answered: User nicht gefunden/);
});

test("an error about an event that is there is thrown", async () => {
  const { world, session } = await signedIn();
  const id = world.mobilizon.add({ title: "Meetup" });
  const { answer } = world.mobilizon;
  world.mobilizon.answer = (call) =>
    /deleteEvent/.test(call.json.query)
      ? { status: 200, json: { errors: [{ status_code: 401, message: "unauthenticated" }] } }
      : answer.call(world.mobilizon, call);
  await assert.rejects(session.remove(id), (error) => error instanceof PublicError && /unauthenticated/.test(error.message));
});

test("an event that is gone is told by the list of events, whatever language the error speaks", async () => {
  const { session } = await signedIn();
  assert.equal(await session.remove("7"), false);
  assert.equal(await session.update("7", { title: "Meetup" }), false);
});

test("a value Mobilizon refuses is marked as invalid and named with its field", async () => {
  const { session } = await signedIn();
  await assert.rejects(session.create({ title: "x" }), { invalid: true, message: "Mobilizon answered: title should be at least 3 character(s)" });
});

test("the list of events comes from every page and is read once per sign-in", async () => {
  const { world, session } = await signedIn();
  for (let count = 0; count < 201; count += 1) {
    world.mobilizon.add({ description: `<p>${count}</p>` });
  }
  assert.equal((await session.known()).size, 201);
  const calls = world.calls.length;
  await session.known();
  assert.equal(world.calls.length, calls);
});
