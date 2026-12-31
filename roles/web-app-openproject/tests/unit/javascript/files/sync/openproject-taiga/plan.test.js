"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { compare, fieldsOf, plan } = require("../../../../../../files/javascript/sync/openproject-taiga/plan");

const NAMES = { left: ["New", "In progress", "Closed", "Rejected"], right: ["New", "In progress", "Done", "Archived"] };
const EMPTY = { text: null, person: null, due: null, sprint: null, epic: null };
const EQUAL = { title: "One", status: "New", ...EMPTY };
const item = (id, fields) => ({ id, label: `#${id}`, stamp: "1", ...EQUAL, ...fields });

const project = (parts = {}) => ({
  key: "garden",
  megabytes: 1,
  statuses: { story: [{ left: "Closed", right: "Done" }, { left: "Closed", right: "Archived" }] },
  pairs: { sprint: { left: new Map(), right: new Map() } },
  left: { statuses: { story: NAMES.left }, items: {} },
  right: { statuses: { story: NAMES.right }, items: {} },
  links: [],
  single: { story: { left: [], right: [] } },
  off: [],
  gone: [],
  strays: [],
  unsure: [],
  waiting: [],
  ...parts,
});

const link = (left, right, { known, times = {}, joined = false } = {}) => ({
  kind: "story",
  item: { left: item("1", left), right: item("2", right) },
  known: known ?? { left: EQUAL, right: EQUAL },
  times,
  joined,
});

test("a field only one side changed goes to the other one in its words", () => {
  const { write, learn, lost } = compare(project(), link({ status: "Closed" }, {}));
  assert.deepEqual(write, { left: {}, right: { status: "Done" } });
  assert.deepEqual(learn, { left: { status: "Closed" }, right: {} });
  assert.deepEqual(lost, []);
});

test("a field both sides changed waits for the times of the changes", () => {
  const both = [{ title: "Left" }, { title: "Right" }];
  assert.deepEqual(compare(project(), link(...both)).unsettled, ["title"]);
  const times = { title: { left: "2026-01-01T10:00:00Z", right: "2026-01-01T10:00:01.5+00:00" } };
  const { write, lost } = compare(project(), link(...both, { times }));
  assert.deepEqual(write.left, { title: "Right" });
  assert.deepEqual(lost, [{ field: "title", side: "left", value: "Left" }]);
});

test("a status without a counterpart is named and changes nothing", () => {
  const actions = plan({ projects: [project({ links: [link({ status: "Rejected" }, {})] })] });
  assert.equal(actions.length, 1);
  assert.equal(actions[0].dry_run, true);
  assert.match(actions[0].text, /the status "Rejected" of story #1 of OpenProject has no counterpart in Taiga/);
});

test("a sprint that is not on the other side yet waits without a word", () => {
  assert.deepEqual(plan({ projects: [project({ links: [link({ sprint: "9" }, {})] })] }), []);
});

test("a pair that agrees needs no action", () => {
  assert.deepEqual(plan({ projects: [project({ links: [link({ status: "Closed" }, { status: "Archived" })] })] }), []);
});

test("a joined pair is kept even when both sides are equal", () => {
  const [action] = plan({ projects: [project({ links: [link({}, {}, { known: {}, joined: true })] })] });
  assert.equal(action.text, "Project garden: join story #1 of OpenProject with story #2 of Taiga");
});

test("a new item goes over with the fields that have a counterpart", () => {
  const source = item("7", { title: "New one", status: "Rejected", sprint: "9", due: "2026-02-03" });
  const [action] = plan({ projects: [project({ single: { story: { left: [source], right: [] } } })] });
  assert.deepEqual([action.do, action.from], ["create", "left"]);
  assert.deepEqual(fieldsOf(project(), "story", "left", source), { title: "New one", due: "2026-02-03" });
});

test("a change of either item gives the action another revision", () => {
  const revision = (stamp) => plan({ projects: [project({ links: [link({ title: "Two", stamp }, {})] })] })[0].revision;
  assert.notEqual(revision("1"), revision("2"));
});

test("a kind that waits for its confirmation has only actions to look at", () => {
  const single = { story: { left: [item("7")], right: [item("8")] } };
  const actions = plan({ projects: [project({ single, waiting: ["story"] })] });
  assert.deepEqual(actions.map(({ dry_run }) => dry_run), [true, true]);
});

test("a deleted item is closed after every other change, so that a sprint its stories leave stays closed", () => {
  const gone = [{ kind: "sprint", gone: "left", item: item("70"), pair: { left: "7", right: "70" } }];
  const actions = plan({ projects: [project({ gone, links: [link({ title: "Two" }, {})] })] });
  assert.deepEqual(actions.map((action) => action.do), ["link", "close"]);
});

test("a kind one application has switched off is named", () => {
  const [action] = plan({ projects: [project({ off: [{ kind: "epic", side: "right" }] })] });
  assert.deepEqual([action.dry_run, action.text], [true, "Project garden: the kind epic is not synced, because it is switched off in Taiga"]);
});
