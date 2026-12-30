"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PERSON, World } = require("./_world");

const DEVELOPMENT = ["development"];

async function closedAfter(article) {
  const world = new World();
  const ticket = world.zammad.add({ title: "The gate squeaks", tags: DEVELOPMENT });
  await world.settle();
  const [item] = world.openproject.items;
  const note = `The work package https://work.example/work_packages/${item.id} is closed.`;
  world.zammad.articles.push({ ticket_id: ticket.id, ...article(note) });
  world.openproject.change(item, { status: "Closed" }, PERSON);
  await world.settle();
  return { note, notes: world.zammad.notes(ticket) };
}

test("a customer who writes the words of the note does not keep it away", async () => {
  const { note, notes } = await closedAfter((body) => ({ internal: false, body }));
  assert.deepEqual(notes, [note]);
});

test("a remark of a colleague that quotes the note is not the note", async () => {
  const { note, notes } = await closedAfter((quoted) => ({ internal: true, body: `Is this right? ${quoted}` }));
  assert.deepEqual(notes, [`Is this right? ${note}`, note]);
});

test("a full last page is followed by one more question and nothing is read twice", async () => {
  const world = new World();
  for (let count = 0; count < 100; count += 1) {
    world.zammad.add({ title: `Ticket ${count}`, tags: DEVELOPMENT });
  }
  assert.equal(new Set((await world.plan()).map(({ ticket }) => ticket)).size, 100);
  assert.deepEqual(world.calls.filter(({ app }) => app === world.zammad).map(({ json }) => json.page), [1, 2]);
});
