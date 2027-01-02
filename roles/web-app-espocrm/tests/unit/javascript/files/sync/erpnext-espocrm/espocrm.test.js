"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { refuses } = require("../../../../../../files/javascript/sync/erpnext-espocrm/espocrm");
const { World } = require("./_world");

test("more companies than one page holds are read once each", async () => {
  const world = new World();
  const names = Array.from({ length: 401 }, (_, count) => `Company ${count}`);
  names.forEach((name) => world.espocrm.company(name));
  const { rights } = (await world.rules.read(world.context)).company;
  assert.deepEqual(rights.map(({ values }) => values.name), names);
});

test("a list that shrinks while it is read ends", async () => {
  const world = new World();
  Array.from({ length: 250 }, (_, count) => world.espocrm.company(`Company ${count}`));
  const { answer } = world.espocrm;
  world.espocrm.answer = (call) => {
    const given = answer.call(world.espocrm, call);
    world.espocrm.tables.Account.length = 200;
    return given;
  };
  assert.equal((await world.rules.read(world.context)).company.rights.length, 200);
});

test("a company nobody changed since it was made counts with the time it was made", async () => {
  const world = new World();
  world.espocrm.company("Garden", { modifiedAt: null });
  assert.equal((await world.rules.read(world.context)).company.rights[0].changed, world.now.getTime());
});

test("a name must not be emptied and a phone needs its country code", () => {
  assert.deepEqual(Object.keys(refuses("company", { name: "", phone: "030123" })), ["name", "phone"]);
  assert.deepEqual(Object.keys(refuses("contact", { firstName: "", lastName: "" })), ["lastName"]);
  assert.deepEqual(refuses("company", { name: "Garden", phone: "+4930123", mail: "" }), {});
  assert.deepEqual(refuses("company", { phone: "" }), {});
});
