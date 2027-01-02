"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { Links, joinsByTitle } = require("../../../../../../files/javascript/sync/openproject-taiga/links");

const items = (...ids) => ids.map((id) => ({ id, title: `Title ${id}` }));
const pair = (left, right, known = {}) => ({ left, right, known: { project: "garden", ...known } });

const linksOf = (left, right, pairs) => new Links("garden", "story", { left: items(...left), right: items(...right) }, pairs);

test("a pair with both items is found, everything without a pair stands alone", () => {
  const links = linksOf(["1", "2"], ["10", "20"], [pair("1", "10")]);
  assert.deepEqual(links.found.map(({ item }) => [item.left.id, item.right.id]), [["1", "10"]]);
  assert.deepEqual([links.alone("left"), links.alone("right")].map((list) => list.map(({ id }) => id)), [["2"], ["20"]]);
});

test("a pair with one item left names the side that lost its item", () => {
  const { halves } = linksOf(["1"], ["20"], [pair("1", "10"), pair("2", "20")]);
  assert.deepEqual(halves.map(({ gone, item }) => [gone, item.id]), [["right", "1"], ["left", "20"]]);
});

test("a half that was closed before, or that belongs to another project, is left alone", () => {
  const links = linksOf(["1"], ["20"], [pair("1", "10", { gone: "right" }), pair("2", "20", { project: "other" })]);
  assert.deepEqual([links.halves, links.found, links.alone("left"), links.alone("right")], [[], [], [], []]);
});

test("an item is joined once, and only when it is there", () => {
  const links = linksOf(["1"], ["10", "20"], []);
  links.join({ left: "1", right: "10" }, {});
  links.join({ left: "1", right: "20" }, {});
  links.join({ left: "9", right: "20" }, {});
  assert.deepEqual(links.found.map(({ item, joined }) => [item.right.id, joined]), [["10", true]]);
});

test("a title joins only when each side has it once", () => {
  const titles = (...names) => names.map((title, index) => ({ id: `${title}${index}`, title }));
  assert.deepEqual(joinsByTitle({ left: titles("a", "b", "b"), right: titles("b", "a", "c") }), [["a0", "a1"]]);
});
