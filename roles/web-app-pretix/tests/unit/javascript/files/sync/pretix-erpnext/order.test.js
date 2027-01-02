"use strict";

const assert = require("node:assert/strict");
const { join } = require("node:path");
const { test } = require("node:test");

const { SYNC } = require("./_world");
const { difference, differs, firstPaid, story, view } = require(join(SYNC, "order"));

const named = (item, variation) => [`Product ${item}`, variation].filter(Boolean).join(" ");
const position = (values = {}) => ({ item: 1, variation: null, price: "23.00", tax_rate: "19.00", tax_value: "3.67", ...values });
const order = (values = {}) => ({ status: "p", positions: [], fees: [], refunds: [], ...values });
const lines = (positions) => view(order({ positions }), named).lines.map(({ name, gross, quantity }) => [name, gross, quantity]);

test("equal positions are one line, another price, tax or variation is another one", () => {
  const positions = [position(), position(), position({ price: "20.00" }), position({ tax_rate: "7.00" }), position({ variation: 5 })];

  assert.deepEqual(lines(positions), [
    ["Product 1", 2300, 2],
    ["Product 1", 2000, 1],
    ["Product 1", 2300, 1],
    ["Product 1 5", 2300, 1],
  ]);
});

test("a price that no binary number meets exactly keeps its cents", () => {
  const [entry] = view(order({ positions: [position({ price: "1.15", tax_value: "0.18" })] }), named).lines;

  assert.deepEqual([entry.gross, entry.tax], [115, 18]);
});

test("a fee is a line with its description, or with its kind", () => {
  const fee = { value: "2.00", tax_rate: "19.00", tax_value: "0.32" };
  const fees = [
    { ...fee, fee_type: "shipping", description: "Letter" },
    { ...fee, fee_type: "payment", description: "" },
  ];

  assert.deepEqual(view(order({ fees }), named).lines.map(({ name }) => name), ["Letter", "Fee (payment)"]);
});

test("a cancelled order holds nothing any more, an expired one does", () => {
  const held = (status) => view(order({ status, positions: [position()] }), named).lines.length;

  assert.deepEqual([held("c"), held("e"), held("n")], [0, 1, 1]);
});

test("the first money counts, and only money that came in", () => {
  const payments = [
    { state: "failed", payment_date: "2026-01-01T10:00:00Z" },
    { state: "confirmed", payment_date: "2026-01-05T10:00:00Z" },
    { state: "refunded", payment_date: "2026-01-03T10:00:00Z" },
    { state: "confirmed", payment_date: null },
  ];

  assert.equal(firstPaid({ payments }), "2026-01-03");
  assert.equal(firstPaid({ payments: [] }), "");
});

test("the difference counts pieces, not lines", () => {
  const before = view(order({ positions: [position(), position(), position({ item: 2 })] }), named);
  const after = view(order({ positions: [position(), position({ item: 3 })] }), named);
  const { gone, added } = difference(before, after);

  assert.deepEqual(gone.map(({ name, quantity }) => [name, quantity]), [["Product 1", 1], ["Product 2", 1]]);
  assert.deepEqual(added.map(({ name, quantity }) => [name, quantity]), [["Product 3", 1]]);
  assert.equal(differs(before, before), false);
  assert.equal(differs(before, after), true);
});

test("the story names every kind of change", () => {
  const before = view(order({ positions: [position()] }), named);
  const refunds = [{ state: "done", amount: "3.00" }, { state: "done", amount: "0.50" }, { state: "failed", amount: "9.00" }];
  const after = view(order({ status: "e", positions: [position({ item: 2 })], refunds }), named);

  assert.equal(
    story("A/2", before, after, "EUR"),
    "A/2: The order has changed in Pretix. Taken away: 1 × Product 1 at 23.00 EUR. Added: 1 × Product 2 at 23.00 EUR. " +
      "The order is now expired. Refunded so far: 3.50 EUR.",
  );
});
