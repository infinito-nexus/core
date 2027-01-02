"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { ACCOUNT } = require("./_desk");
const { open } = require("./_world");

const QUESTION = { topic: "Broken lamp", mail: "dora@example.org" };

async function ticketOf(texts, prepare = () => {}) {
  const { engine, form } = await open("zammad");
  prepare(engine.desk);
  engine.cloud.submit(form, texts);
  await engine.settle();
  return engine.desk.tickets.at(-1);
}

test("the first message is a note of the customer, which Zammad does not answer by itself", async () => {
  const { article, customer_id: customer, group } = await ticketOf(QUESTION);
  assert.deepEqual([customer, group], ["guess:dora@example.org", "Service"]);
  assert.deepEqual([article.type, article.sender, article.internal, article.content_type], ["note", "Customer", false, "text/plain"]);
});

test("an answer without a usable mail address becomes a ticket of the account", async () => {
  assert.equal((await ticketOf({ topic: "Lamp", mail: "call me" })).customer_id, ACCOUNT);
  assert.equal((await ticketOf({ topic: "Lamp" })).customer_id, ACCOUNT);
  const refused = await ticketOf(QUESTION, (desk) => desk.refused.push("dora@example.org"));
  assert.equal(refused.customer_id, ACCOUNT);
  assert.match(refused.article.body, /dora@example\.org/);
});

test("an answer without a title gets one", async () => {
  assert.equal((await ticketOf({ mail: "dora@example.org" })).title, "Answer 1 of form hash1");
});

test("a mail with the subject of a mark does not pass as the ticket of an answer", async () => {
  const ticket = await ticketOf(QUESTION, (desk) => desk.ticket("Answer 1 of form hash1"));
  assert.equal(ticket.title, "Broken lamp");
});

test("a group Zammad does not know is an error and not a ticket of the account", async () => {
  const { engine, form } = await open("zammad");
  engine.desk.groups = [];
  engine.cloud.submit(form, QUESTION);
  await assert.rejects(engine.run(), { status: 422 });
  assert.deepEqual(engine.desk.tickets, []);
});

test("an outage is passed on, so that the engine tries again", async () => {
  const { engine, form } = await open("zammad");
  engine.cloud.submit(form, QUESTION);
  engine.failing = ({ method, path }) => method === "POST" && path === "/api/v1/tickets";
  await assert.rejects(engine.run(), { status: 502 });
  assert.equal(engine.calls.filter(({ path }) => path === "/api/v1/tickets").length, 1);
});
