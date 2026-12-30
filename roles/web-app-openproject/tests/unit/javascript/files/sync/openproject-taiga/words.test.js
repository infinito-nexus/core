"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { shown, translated } = require("../../../../../../files/javascript/sync/openproject-taiga/words");

const project = {
  people: { left: { anna: 2, bert: 3, dora: 5 }, right: { anna: 12, bert: 13 } },
  statuses: { story: [{ left: "In progress", right: "In progress" }, { left: "In progress", right: "Ready for test" }] },
  pairs: { sprint: { left: new Map([["7", "70"]]), right: new Map([["70", "7"], ["80", "8"]]) } },
  left: { members: ["2"], statuses: { story: ["New", "In progress"] }, items: { sprint: [{ id: "7", title: "Spring" }, { id: "8", closed: true }] } },
  right: { members: ["12", "13"], statuses: { story: ["New", "In progress", "Ready for test"] }, items: { sprint: [{ id: "70" }] } },
};

test("a status goes over by the first row of the table that holds it, or by its name", () => {
  assert.equal(translated(project, "story", "status", "left", "In progress"), "In progress");
  assert.equal(translated(project, "story", "status", "right", "Ready for test"), "In progress");
  assert.equal(translated(project, "story", "status", "right", "New"), "New");
});

test("a person goes over only by the identity both applications know", () => {
  assert.equal(translated(project, "story", "person", "left", "2"), "12");
  assert.equal(translated(project, "story", "person", "left", "5"), undefined);
  assert.equal(translated(project, "story", "person", "left", "99"), undefined);
});

test("a person who is no member of the other project is not assigned there", () => {
  assert.equal(translated(project, "story", "person", "right", "13"), undefined);
});

test("a sprint goes over as its counterpart, but not into a version that is closed", () => {
  assert.equal(translated(project, "story", "sprint", "left", "7"), "70");
  assert.equal(translated(project, "story", "sprint", "right", "70"), "7");
  assert.equal(translated(project, "story", "sprint", "right", "80"), undefined);
});

test("an empty value stays empty, unless the other side needs one", () => {
  assert.equal(translated(project, "story", "due", "left", null), null);
  assert.equal(translated(project, "sprint", "end", "left", null), undefined);
});

test("a person reads names instead of ids", () => {
  assert.equal(shown(project, "person", "right", "13"), "bert");
  assert.equal(shown(project, "sprint", "left", "7"), "Spring");
  assert.equal(shown(project, "due", "left", null), "(empty)");
  assert.equal(shown(project, "text", "left", "Words"), "Words");
});
