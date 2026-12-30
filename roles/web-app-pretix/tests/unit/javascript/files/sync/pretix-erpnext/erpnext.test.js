"use strict";

const assert = require("node:assert/strict");
const { join } = require("node:path");
const { test } = require("node:test");

const { SYNC, world } = require("./_world");
const { erpnext } = require(join(SYNC, "erpnext"));

const EVENT = { name: "Summer party", currency: "EUR" };
const line = (values = {}) => ({ name: "Ticket", gross: 2300, tax: 367, rate: 19, quantity: 1, ...values });

function connect(changes = {}) {
  const { books, helpers, settings } = world();
  return { books, client: erpnext(helpers, { ...settings.erpnext, ...changes }) };
}

test("an order without tax names none, so that ERPNext does not add its own", async () => {
  const { books, client } = connect();
  await client.write({ number: "A", lines: [line({ gross: 2000, tax: 0, rate: 0 })], event: EVENT, remarks: "" });

  const [draft] = books.invoices;
  assert.equal(draft.grand_total, 20);
  assert.deepEqual(draft.taxes.map(({ tax_amount: tax }) => tax), [0]);
});

test("a tax without an account, another currency and a missing customer end at once with their reason", async () => {
  const refused = (client, changes) => client.write({ number: "A", lines: [line()], event: EVENT, remarks: "", ...changes });
  const { books, client } = connect();

  await assert.rejects(refused(client, { lines: [line({ rate: 20 })] }), { message: "The settings name no account for a tax of 20 %", transient: false });
  await assert.rejects(refused(client, { event: { ...EVENT, currency: "CHF" } }), { message: /sells in CHF.*kept in EUR/, transient: false });
  await assert.rejects(refused(connect({ customer: "Nobody" }).client, {}), {
    message: "ERPNext refuses the draft. It needs the customer Nobody, the unit Unit and the accounts VAT 19% - CL",
    transient: false,
  });
  assert.deepEqual(books.invoices, []);
});

test("another failure keeps its own error, so the engine tries again", async () => {
  const { client } = connect({ token: "wrongwrong12" });

  await assert.rejects(client.write({ number: "A", lines: [line()], event: EVENT, remarks: "" }), { status: 401 });
});

test("a long name fits the field of ERPNext and stands in full in the description", async () => {
  const { books, client } = connect();
  const name = "x".repeat(200);
  await client.write({ number: "A", lines: [line({ name })], event: EVENT, remarks: "" });

  const [{ item_name: short, description }] = books.invoices[0].items;
  assert.equal(short.length, 140);
  assert.equal(description, `Summer party: ${name}`);
});

test("a note is found by its own mark and not by a longer one", async () => {
  const { client } = connect();
  await client.tell("INV", "SUMMER-A/21: The order has changed.");

  assert.equal(await client.told("INV", "SUMMER-A/21"), true);
  assert.equal(await client.told("INV", "SUMMER-A/2"), false);
});

test("a cancelled document is not the one of the order any more", async () => {
  const { books, client } = connect();
  await client.write({ number: "A", lines: [line()], event: EVENT, remarks: "" });
  const [draft] = books.invoices;
  assert.deepEqual(await client.find("A"), { name: draft.name, booked: false });
  books.book(draft);
  assert.deepEqual(await client.find("A"), { name: draft.name, booked: true });
  draft.docstatus = 2;
  assert.equal(await client.find("A"), undefined);
});
