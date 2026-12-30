"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { marker, merge } = require("../../../../../../files/javascript/sync/erpnext-espocrm/merge");

const mark = marker("key");
const entry = (values, changed) => ({ values, changed });
const merged = (left, right, known = {}) => merge(["town", "mail"], left, right, known, mark);

test("entries that meet for the first time fill each other's empty fields", () => {
  const writes = merged(entry({ town: "Bonn", mail: "" }, 9), entry({ town: "", mail: "a@example.org" }, 1));
  assert.deepEqual(writes, { left: { mail: "a@example.org" }, right: { town: "Bonn" } });
});

test("two filled fields that differ take the value of the entry saved last", () => {
  assert.deepEqual(merged(entry({ town: "Bonn" }, 1), entry({ town: "Berlin" }, 2)), { left: { town: "Berlin" }, right: {} });
  assert.deepEqual(merged(entry({ town: "Bonn" }, 2), entry({ town: "Berlin" }, 1)), { left: {}, right: { town: "Bonn" } });
});

test("the side that moved wins, also over an entry saved later and also with an empty value", () => {
  const known = { town: mark("town", "Bonn"), mail: mark("mail", "a@example.org") };
  const left = entry({ town: "Berlin", mail: "" }, 1);
  const right = entry({ town: "Bonn", mail: "a@example.org" }, 2);
  assert.deepEqual(merged(left, right, known), { left: {}, right: { town: "Berlin", mail: "" } });
});

test("a mark differs by field, value and key and shows no value", () => {
  const marks = [mark("town", "Bonn"), mark("mail", "Bonn"), mark("town", "Berlin"), marker("other")("town", "Bonn")];
  assert.equal(new Set(marks).size, 4);
  assert.equal(mark("town", "Bonn"), marks[0]);
  assert.doesNotMatch(marks.join(" "), /Bonn|Berlin/);
});
