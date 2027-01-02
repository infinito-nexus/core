"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { refusal } = require("../../../../../../files/javascript/sync/openproject-taiga/access");
const { ANNA, PERSON, PublicError, SETTINGS, World } = require("./_world");
const { SEES_PART } = require("./_taiga");

const people = { left: { anna: 2, bert: 3 }, right: { anna: 12, bert: 13, carl: 14 } };
const side = (readers, limited = []) => ({ private: true, readers, limited });
const sides = (left, right) => ({ left: side(left), right: side(right) });

test("a private project with the same people on both sides is synced", () => {
  assert.equal(refusal(sides(["2", "3"], ["13", "12"]), {}, people), null);
});

test("a member only one side has stops the project, in both directions", () => {
  assert.match(refusal(sides(["2"], ["12", "14"]), {}, people), /the members 14 of Taiga cannot read it in OpenProject/);
  assert.match(refusal(sides(["2", "3"], ["12"]), {}, people), /the members 3 of OpenProject cannot read it in Taiga/);
});

test("a member whose role hides the work in one application stops the project", async () => {
  const blind = new World();
  blind.garden.left.blind = [`users/${ANNA.openproject}`];
  assert.match((await blind.plan())[0].text, /the members 12 of Taiga cannot read it in OpenProject$/);
  const partly = new World();
  partly.garden.right.members.find(({ id }) => id === ANNA.taiga).role = SEES_PART;
  assert.match((await partly.plan())[0].text, /the role of the members 12 of Taiga does not show them all of it$/);
});

test("a right to a part of Taiga that is switched off is not asked for", async () => {
  const world = new World();
  world.garden.right.roles.forEach((role) => Object.assign(role, { permissions: role.permissions.filter((name) => name !== "view_epics") }));
  assert.match((await world.plan())[0].text, /does not show them all of it$/);
  world.garden.right.is_epics_activated = false;
  assert.deepEqual((await world.plan()).map(({ key }) => key), ["off garden epic"]);
});

test("a member without a known identity stops the project", () => {
  assert.match(refusal(sides(["2", "8"], ["12"]), {}, people), /no Keycloak identity is known for the members 8 of OpenProject/);
});

test("the same number on both sides is not the same person", () => {
  assert.notEqual(refusal(sides(["2"], ["2"]), {}, { left: { anna: 2 }, right: { bert: 2 } }), null);
});

test("a project that only one side hides is never synced", () => {
  const project = { left: side([]), right: { ...side([]), private: false } };
  assert.match(refusal(project, { public: true }, people), /private in OpenProject and public in Taiga/);
});

test("a public project needs the word of the operator", () => {
  const project = { left: { ...side(["2"]), private: false }, right: { ...side(["14"]), private: false } };
  assert.match(refusal(project, {}, people), /everybody can read it/);
  assert.equal(refusal(project, { public: true }, people), null);
});

test("a refused project writes nothing and does not stop the others", async () => {
  const world = new World({ settings: { projects: [...SETTINGS.projects, { openproject: "shed", taiga: "team-shed" }] } });
  world.garden.right.members.push({ id: 14 });
  const shed = world.openproject.addProject("shed", { public: false, members: ["users/2"] });
  world.taiga.addProject("team-shed", { is_private: true, members: [{ id: 12 }] });
  world.openproject.add(world.garden.left, { subject: "Private" }, PERSON);
  world.openproject.add(shed, { subject: "Shared" }, PERSON);
  const [refused, allowed] = await world.plan();
  await assert.rejects(world.rules.apply(refused, world.context), (error) => error instanceof PublicError && error.transient === false);
  await world.rules.apply(allowed, world.context);
  assert.deepEqual(world.titles("taiga"), ["Shared: New"]);
});
