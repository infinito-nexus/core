"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { isEmpty, other, perSide, same } = require("../../../../../../files/javascript/sync/openproject-taiga/kinds");

test("each side names the other one", () => {
  assert.deepEqual(perSide(other), { left: "right", right: "left" });
});

test("a missing value equals an empty one, and lists compare by what they hold", () => {
  assert.equal(same(undefined, null), true);
  assert.equal(same(["a"], ["a"]), true);
  assert.equal(same("", null), false);
});

test("an object without entries is empty", () => {
  assert.equal(isEmpty({}), true);
  assert.equal(isEmpty({ title: null }), false);
});
