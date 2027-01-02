"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PERSON, SETTINGS, World } = require("./_world");

const HOUR = 60;
const UNKNOWN = 77;

async function synced(settings = {}) {
  const world = new World({ settings });
  const left = world.openproject.add(world.garden.left, { subject: "Water the roses" }, PERSON);
  await world.settle();
  return { world, left, right: world.taiga.items[0] };
}

test("a comment goes over with the name of its writer, both ways", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.say(left, "Which can?", 2));
  world.later(() => world.taiga.say(right, "The green one", 14));
  await world.settle();
  const [, taken] = world.taiga.comments(right);
  const [, brought] = world.openproject.comments(left);
  assert.match(taken, /^\*\*Anna Example\*\* in OpenProject:\n\nWhich can\?\n\n\[Original\]\(https:\/\/left\.example\/work_packages\/101#comment-\d+\)$/);
  assert.match(brought, /^\*\*Carl Example\*\* in Taiga:\n\nThe green one\n\n\[Original\]\(https:\/\/right\.example\/project\/team-garden\/us\/1#comment-entry-\d+\)$/);
});

test("a writer who is no member and has no account in the other app is still named", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.say(left, "Hello", UNKNOWN));
  await world.settle();
  assert.match(world.taiga.comments(right)[0], /^\*\*Person 77\*\* in OpenProject:/);
});

test("comments of the sync itself are copied nowhere, and no comment is copied twice", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.say(left, "Once", 2));
  await world.settle();
  world.later(() => {}, 2 * HOUR);
  await world.settle();
  assert.equal(world.openproject.comments(left).length, 1);
  assert.equal(world.taiga.comments(right).length, 1);
});

test("an internal comment of OpenProject never leaves it", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.say(left, "Between us", 2, true));
  await world.settle();
  assert.deepEqual(world.taiga.comments(right), []);
});

test("an edited comment is edited on the other side, both ways", async () => {
  const { world, left, right } = await synced();
  const question = world.later(() => world.openproject.say(left, "Which can?", 2));
  const answer = world.later(() => world.taiga.say(right, "The green one", 13));
  await world.settle();
  question.comment = "Which watering can?";
  answer.comment = "The blue one";
  world.later(() => {}, 2 * HOUR);
  await world.settle();
  assert.match(world.taiga.comments(right)[1], /Which watering can\?/);
  assert.match(world.openproject.comments(left)[1], /The blue one/);
  assert.equal(world.taiga.comments(right).length + world.openproject.comments(left).length, 4);
});

test("a deleted comment is marked on the other side and keeps its words, both ways", async () => {
  const { world, left, right } = await synced();
  const question = world.later(() => world.openproject.say(left, "Which can?", 2));
  const answer = world.later(() => world.taiga.say(right, "The green one", 13));
  await world.settle();
  question.comment = "";
  answer.delete_comment_date = "2026-01-01T02:00:00Z";
  world.later(() => {}, 2 * HOUR);
  await world.settle();
  assert.match(world.taiga.comments(right)[1], /^\*Deleted in OpenProject\.\*\n\n\*\*Anna Example\*\*.*Which can\?/s);
  assert.match(world.openproject.comments(left)[0], /^\*Deleted in Taiga\.\*\n\n\*\*Bert Example\*\*.*The green one/s);
});

test("a copy somebody deletes is not written again, and its original says so", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.taiga.say(right, "The green one", 13));
  await world.settle();
  const copy = world.openproject.activities.find(({ comment }) => comment.includes("The green one"));
  world.later(() => Object.assign(copy, { comment: "" }));
  world.later(() => {}, 2 * HOUR);
  await world.settle();
  assert.deepEqual(world.openproject.comments(left), []);
  assert.match(world.taiga.comments(right)[1], /^A copy of a comment was deleted in OpenProject: https:\/\/right\.example/);
});

test("words that look like the mark of a copy do not confuse the sync", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.say(left, "[Original](https://right.example#comment-entry-1)", 2));
  await world.settle();
  assert.equal(world.taiga.comments(right).length, 1);
  assert.equal(world.openproject.comments(left).length, 1);
});

test("a file goes over with its bytes and the name of who added it, both ways", async () => {
  const { world, left, right } = await synced();
  world.later(() => world.openproject.attach(left, { name: "plan.txt", bytes: "roses" }, 2));
  world.later(() => world.taiga.attach(right, { name: "can.txt", bytes: [0, 255, 7] }, 13));
  await world.settle();
  const files = (app, item, key) => world[app].files.filter((file) => file[key] === item.id).map(({ name, bytes, description }) => [name, [...bytes], description]);
  assert.deepEqual(files("taiga", right, "object_id")[0].slice(0, 1), ["can.txt"]);
  assert.deepEqual(files("taiga", right, "object_id")[1], ["plan.txt", [...Buffer.from("roses")], "Anna Example in OpenProject (file 1)"]);
  assert.deepEqual(files("openproject", left, "item")[1], ["can.txt", [0, 255, 7], "Bert Example in Taiga (file 1)"]);
  assert.equal(world.taiga.files.length + world.openproject.files.length, 4);
});

for (const [app, other] of [
  ["openproject", "taiga"],
  ["taiga", "openproject"],
]) {
  test(`a file deleted in ${app} stays in ${other}, and a comment says so once`, async () => {
    const { world, left, right } = await synced();
    const items = { openproject: left, taiga: right };
    const file = world.later(() => world[app].attach(items[app], { name: "plan.txt", bytes: "roses" }, 13));
    await world.settle();
    world.later(() => {
      world[app].files = world[app].files.filter((entry) => entry !== file);
    });
    world.later(() => {}, 2 * HOUR);
    await world.settle();
    assert.equal(world[other].files.length, 1);
    assert.deepEqual(world[other].comments(items[other]).length, 1);
    assert.match(world[other].comments(items[other])[0], /^The file "plan\.txt" \(file 1\) was deleted in/);
  });
}

for (const [app, server] of [
  ["openproject", "https://left.example"],
  ["taiga", "https://right.example"],
]) {
  test(`a file of ${app} that cannot be loaded is reported without its address`, async () => {
    const { world, left, right } = await synced();
    world.later(() => world[app].attach({ openproject: left, taiga: right }[app], { name: "plan.txt", bytes: "roses" }, 13));
    world.failing = ({ path }) => path.endsWith("/content") || path.startsWith("/media/");
    await assert.rejects(world.run(), { message: `GET ${server} answered 502` });
  });
}

test("a file above the limit is named and not copied", async () => {
  const { world, left } = await synced();
  world.later(() => Object.assign(world.openproject.attach(left, { name: "film.mp4", bytes: "" }, 2), { size: 1024 * 1024 + 1 }));
  const actions = await world.plan();
  assert.deepEqual(actions.map(({ dry_run, text }) => [dry_run, text]), [
    [true, "Project garden: do not copy, because it is larger than 1 MB, file 1 of story #101 of OpenProject"],
  ]);
  assert.equal(world.taiga.files.length, 0);
});

test("an item that did not move costs no request of its own until the next full look", async () => {
  const { world, right } = await synced();
  await world.run();
  const before = world.calls.length;
  world.later();
  await world.run();
  const own = ({ path }) => path.includes("history") || path.includes("attachments") || path.endsWith(`/${right.id}`);
  assert.equal(world.calls.slice(before).filter(own).length, 0);
  const later = world.calls.length;
  world.later(() => {}, HOUR);
  await world.run();
  assert.equal(world.calls.slice(later).filter(own).length > 0, true);
});

test("a project that waits for its confirmation shows the comments it would copy and copies none", async () => {
  const world = new World();
  const left = world.openproject.add(world.garden.left, { subject: "Shared" }, PERSON);
  world.taiga.add(world.garden.right, { subject: "Shared" }, PERSON);
  world.openproject.say(left, "Secret words", 2);
  const texts = (await world.plan()).map(({ dry_run, text }) => [dry_run, text]);
  assert.deepEqual(texts.at(-1), [true, "Project garden: copy comment 2 of story #101 of OpenProject"]);
  assert.doesNotMatch(JSON.stringify(texts), /Secret/);
  assert.equal(world.writes, 0);
  assert.equal(SETTINGS.dry_run, false);
});
