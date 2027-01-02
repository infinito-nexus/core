"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { equal, merge } = require("../../../../../files/javascript/lock/merge");

const tab = (id, text) => [
  { id, type: "tab", label: `Tab ${id}` },
  { id: `${id}1`, type: "function", z: id, func: text },
];
const names = (flows) => flows.filter((node) => node.type === "tab").map((node) => node.id).sort();
const textOf = (flows, id) => flows.find((node) => node.id === `${id}1`)?.func;

test("a changed flow is restored with the lock closed and kept with it open", () => {
  const given = { reviewed: tab("a", "ours"), base: tab("a", "ours"), current: tab("a", "theirs") };
  const closed = merge({ ...given, open: false });
  assert.deepEqual([textOf(closed.flows, "a"), closed.lost, closed.differing], ["ours", ["Tab a"], []]);
  const open = merge({ ...given, open: true });
  assert.deepEqual([textOf(open.flows, "a"), open.lost, open.differing], ["theirs", [], ["Tab a"]]);
});

test("a flow nobody changed follows the repository in both cases", () => {
  const given = { reviewed: tab("a", "new"), base: tab("a", "old"), current: tab("a", "old") };
  [true, false].forEach((open) => {
    const result = merge({ ...given, open });
    assert.deepEqual([textOf(result.flows, "a"), result.lost, result.differing], ["new", [], []]);
  });
});

test("a flow a person added stays only with the lock open", () => {
  const given = { reviewed: tab("a", "ours"), base: tab("a", "ours"), current: [...tab("a", "ours"), ...tab("b", "theirs")] };
  const open = merge({ ...given, open: true });
  assert.deepEqual([names(open.flows), open.lost, open.differing], [["a", "b"], [], ["Tab b"]]);
  const closed = merge({ ...given, open: false });
  assert.deepEqual([names(closed.flows), closed.lost], [["a"], ["Tab b"]]);
});

test("a flow a person deleted comes back only with the lock closed", () => {
  const given = { reviewed: tab("a", "ours"), base: tab("a", "ours"), current: [] };
  const open = merge({ ...given, open: true });
  assert.deepEqual([open.flows, open.differing], [[], ["Tab a"]]);
  assert.deepEqual(names(merge({ ...given, open: false }).flows), ["a"]);
});

test("a flow that left the repository goes, and it is lost when a person changed it", () => {
  const given = { reviewed: [], base: tab("a", "ours") };
  [true, false].forEach((open) => {
    const own = merge({ ...given, current: tab("a", "ours"), open });
    assert.deepEqual([own.flows, own.lost], [[], []]);
    const theirs = merge({ ...given, current: tab("a", "theirs"), open });
    assert.deepEqual([theirs.flows, theirs.lost, theirs.differing], [[], ["Tab a"], []]);
  });
});

test("a new flow of the repository joins those of a person", () => {
  const result = merge({ reviewed: [...tab("a", "ours"), ...tab("c", "ours")], base: tab("a", "ours"), current: tab("a", "theirs"), open: true });
  assert.deepEqual([names(result.flows), result.differing], [["a", "c"], ["Tab a"]]);
});

test("an own change that equals the new reviewed flow differs no longer", () => {
  const result = merge({ reviewed: tab("a", "new"), base: tab("a", "old"), current: tab("a", "new"), open: true });
  assert.deepEqual([result.lost, result.differing], [[], []]);
});

test("what a deploy wrote before it broke off is no change of a person", () => {
  const given = { reviewed: tab("a", "third"), base: tab("a", "first"), current: tab("a", "second"), open: true };
  assert.deepEqual(merge(given).differing, ["Tab a"]);
  const known = merge({ ...given, coming: tab("a", "second") });
  assert.deepEqual([textOf(known.flows, "a"), known.differing], ["third", []]);
});

test("a node whose tab does not exist counts as a flow of its own", () => {
  const theirs = [...tab("a", "ours"), { id: "b1", type: "function", name: "Astray", z: "b" }];
  assert.equal(equal(tab("a", "ours"), theirs), false);
  const given = { reviewed: tab("a", "ours"), base: tab("a", "ours"), current: theirs };
  const closed = merge({ ...given, open: false });
  assert.deepEqual([closed.flows, closed.lost], [tab("a", "ours"), ["Astray"]]);
  const open = merge({ ...given, open: true });
  assert.deepEqual([open.flows, open.differing], [theirs, ["Astray"]]);
});

test("neither the order nor a credential makes a flow another one", () => {
  const [owner, node] = tab("a", "ours");
  assert.equal(equal([owner, node], [{ ...node, credentials: { config: "x" } }, { type: "tab", label: "Tab a", id: "a" }]), true);
  assert.equal(equal(tab("a", "ours"), tab("a", "theirs")), false);
  assert.equal(equal(tab("a", "ours"), []), false);
});
