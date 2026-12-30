"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { open } = require("./_world");

const PERSON = { "First name": "Dora", "Last name": "Doe", Mail: "dora@example.org", Phone: "+49 (30) 123-456", Wishes: "A lamp" };

async function answered(texts, prepare = () => {}) {
  const { engine, form } = await open("espocrm");
  prepare(engine.crm);
  engine.cloud.submit(form, texts);
  await engine.settle();
  return engine;
}

test("an answer becomes a contact with every question of the table in its description", async () => {
  const { crm } = await answered(PERSON);
  const [{ description, ...contact }] = crm.contacts;
  assert.deepEqual(contact, { id: "contact1", firstName: "Dora", lastName: "Doe", emailAddress: "dora@example.org", phoneNumber: "+4930123456" });
  assert.match(description, /^Answer 1 of form hash1\n\nFirst name\nDora\n[^]*Phone\n\+49 \(30\) 123-456\n\nWishes\nA lamp\n/);
});

test("a contact that has the mail address already is not changed, its stream holds the answer", async () => {
  const known = { firstName: "Theodora", lastName: "Doe", emailAddress: "dora@example.org" };
  const { crm } = await answered(PERSON, (entry) => entry.add("Contact", known));
  assert.deepEqual(crm.contacts, [{ id: "contact1", ...known }]);
  const [{ type, parentType, parentId, post }] = crm.notes;
  assert.deepEqual([type, parentType, parentId], ["Post", "Contact", "contact1"]);
  assert.match(post, /^Answer 1 of form hash1\n[^]*Wishes\nA lamp/);
});

test("a post that was written but not noted down is found and not repeated", async () => {
  const { engine, form } = await open("espocrm");
  engine.crm.add("Contact", { lastName: "Doe", emailAddress: "dora@example.org" });
  engine.cloud.submit(form, PERSON);
  const [action] = await engine.plan();
  await engine.rules.apply(action, engine.context);
  await engine.state.dropPair("answer", "hash1/1");
  await engine.settle();
  assert.equal(engine.crm.notes.length, 1);
});

test("two people of the same name are two contacts", async () => {
  const { crm } = await answered(PERSON, (entry) => entry.add("Contact", { firstName: "Dora", lastName: "Doe" }));
  assert.equal(crm.contacts.length, 2);
});

test("a value EspoCRM would refuse stays in the description and stops nothing", async () => {
  const { crm } = await answered({ ...PERSON, Phone: "030 1234", Mail: "none" });
  const [{ description, phoneNumber, emailAddress }] = crm.contacts;
  assert.deepEqual([phoneNumber, emailAddress], [undefined, undefined]);
  assert.match(description, /Mail\nnone\n\nPhone\n030 1234\n/);

  const odd = await answered({ ...PERSON, Mail: "do!ra@example.org" });
  assert.equal(odd.crm.contacts[0].emailAddress, undefined);
});

test("an answer without a name is a contact named by its number", async () => {
  const { crm } = await answered({ Mail: "dora@example.org" });
  assert.equal(crm.contacts[0].lastName, "Answer 1 of form hash1");
});
