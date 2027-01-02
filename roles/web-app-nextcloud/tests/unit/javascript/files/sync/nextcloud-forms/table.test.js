"use strict";

const assert = require("node:assert/strict");
const { join } = require("node:path");
const { test } = require("node:test");

const { SYNC } = require("./_world");
const { address, fault, letter, says, values } = require(join(SYNC, "table"));

const QUESTIONS = [
  { id: 1, name: "topic", text: "About" },
  { id: 2, name: "", text: "topic" },
  { id: 3, name: "", text: "Days\nyou can come" },
];

test("the notice counts word for word, whatever the line breaks are", () => {
  assert.ok(says("Hello.\nIt goes\n to the  desk. Bye", "It goes to the desk."));
  assert.ok(!says("It goes to the desk", "It goes to the desk."));
  assert.ok(!says(null, "It goes to the desk."));
});

test("a technical name wins over the text of another question", () => {
  const { values: found } = values(QUESTIONS, { title: "topic" }, { line: 50, text: 50 }, { answers: [{ questionId: 1, text: "Lamp" }] });
  assert.deepEqual(found, { title: "Lamp" });
  assert.equal(fault(QUESTIONS, { title: "topic", text: ["Days you can come"] }), undefined);
  assert.equal(fault(QUESTIONS, { text: ["Hours"] }), 'has no question "Hours"');
});

test("several choices stand in one value, a missing answer is a dash in the text and empty as a value", () => {
  const answers = [
    { questionId: 3, text: "Monday" },
    { questionId: 3, text: "Friday" },
  ];
  const filled = values(QUESTIONS, { title: "topic", text: ["Days you can come", "topic"] }, { line: 50, text: 200 }, { answers });
  assert.deepEqual(filled, { values: { title: "" }, told: "About\n-\n\nDays you can come\nMonday, Friday" });
});

test("a long answer is cut and a single value keeps to one line", () => {
  const answers = [{ questionId: 1, text: "one\ntwo three four" }];
  const filled = values(QUESTIONS, { title: "topic" }, { line: 10, text: 14 }, { answers });
  assert.deepEqual(filled, { values: { title: "one two t…" }, told: "About\none\ntwo…" });
});

test("only one plain mail address counts as one", () => {
  assert.equal(address("dora@example.org"), "dora@example.org");
  ["", undefined, "dora", "dora@example", "a@b.org, c@d.org", "Dora <dora@example.org>"].forEach((value) => assert.equal(address(value), undefined));
});

test("a reader learns that nobody checked who wrote", () => {
  const text = letter({ told: "About\nLamp", link: "https://cloud.example/x" });
  assert.equal(text, "About\nLamp\n\nSent through a form. Nobody has checked who wrote it.\nhttps://cloud.example/x");
});
