"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { match } = require("../../../../../../files/javascript/sync/erpnext-espocrm/match");

const entry = (id, values = {}) => ({ id, number: "", proof: "", words: [], fresh: true, able: true, ...values });
const ids = ({ left, right }) => [left?.id, right?.id];

function shown(lefts, rights, pairs = []) {
  const { joined, unclear, create } = match(lefts, rights, pairs);
  return {
    joined: joined.map((pair) => [...ids(pair), pair.known]),
    unclear: unclear.map((pair) => [...ids(pair), pair.reason]),
    create: [create.left.map(({ id }) => id), create.right.map(({ id }) => id)],
  };
}

test("one number on one side is enough to join", () => {
  const { joined, create } = shown([entry("A", { number: "1" }), entry("B")], [entry("1"), entry("2", { number: "B" })]);
  assert.deepEqual(joined, [
    ["A", "1", undefined],
    ["B", "2", undefined],
  ]);
  assert.deepEqual(create, [[], []]);
});

test("a number that two entries claim joins none of them", () => {
  const { joined, unclear, create } = shown([entry("A", { number: "1" }), entry("B", { number: "1" })], [entry("1", { number: "A" })]);
  assert.deepEqual(joined, []);
  assert.deepEqual(unclear, [
    ["A", "1", "number"],
    ["B", "1", "number"],
  ]);
  assert.deepEqual(create, [[], []]);
});

test("a number nobody has is listed, unless an earlier run knew its entry", () => {
  const lefts = [entry("A", { number: "9" })];
  assert.deepEqual(shown(lefts, []).unclear, [["A", undefined, "unknown"]]);
  assert.deepEqual(shown(lefts, [], [{ left: "A", right: "9", known: {} }]), { joined: [], unclear: [], create: [[], []] });
  const rights = [entry("1", { number: "Z" })];
  assert.deepEqual(shown([], rights).unclear, [[undefined, "1", "unknown"]]);
  assert.deepEqual(shown([], rights, [{ left: "Z", right: "1", known: {} }]).unclear, []);
});

test("a VAT number joins when it is the only one on both sides", () => {
  const lefts = [entry("A", { proof: "DE1" }), entry("B", { proof: "DE2" }), entry("C", { proof: "DE2" })];
  const rights = [entry("1", { proof: "DE1" }), entry("2", { proof: "DE2" })];
  const { joined, unclear, create } = shown(lefts, rights);
  assert.deepEqual(joined, [["A", "1", undefined]]);
  assert.deepEqual(unclear, [
    ["B", "2", "proof"],
    ["C", "2", "proof"],
  ]);
  assert.deepEqual(create, [[], []]);
});

test("the VAT number of a company that is joined already creates no second one", () => {
  const lefts = [entry("A", { number: "1", proof: "DE1" })];
  const rights = [entry("1", { proof: "DE1" }), entry("2", { proof: "DE1" })];
  assert.deepEqual(shown(lefts, rights).unclear, [["A", "2", "proof"]]);
  assert.deepEqual(shown(lefts, rights).create, [[], []]);
});

test("a common word never joins and never creates", () => {
  assert.deepEqual(shown([entry("A", { words: ["garden"] })], [entry("1", { words: ["garden"] })]), {
    joined: [],
    unclear: [["A", "1", "words"]],
    create: [[], []],
  });
});

test("the order of a person creates an entry in spite of a common word, if it can be created at all", () => {
  const rights = [entry("1", { words: ["garden"], number: "new" }), entry("2", { number: "new", able: false }), entry("3", { fresh: false, number: "new" })];
  assert.deepEqual(shown([entry("A", { words: ["garden"], number: "1" })], rights).create, [[], ["3"]]);
  assert.deepEqual(shown([entry("A", { words: ["garden"], number: "new" })], rights).create, [["A"], ["1", "3"]]);
});

test("what an earlier run knew belongs to the pair, also after a new name on the left", () => {
  const known = { name: "mark" };
  const rights = [entry("1")];
  assert.deepEqual(shown([entry("A", { number: "1" })], rights, [{ left: "A", right: "1", known }]).joined, [["A", "1", known]]);
  assert.deepEqual(shown([entry("B", { number: "1" })], rights, [{ left: "A", right: "1", known }]).joined, [["B", "1", known]]);
  assert.deepEqual(shown([entry("A"), entry("B", { number: "1" })], rights, [{ left: "A", right: "1", known }]).joined, [["B", "1", undefined]]);
});
