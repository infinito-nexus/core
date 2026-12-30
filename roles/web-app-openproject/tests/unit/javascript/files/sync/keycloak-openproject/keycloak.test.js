"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { keycloak } = require("../../../../../../files/javascript/sync/keycloak-openproject/keycloak");
const { SETTINGS, World } = require("./_world");

const accountsOf = (world, settings = {}) => keycloak(world.helpers, { ...SETTINGS.keycloak, ...settings }).accounts();

test("every page of a long list is read", async () => {
  const world = new World();
  for (let count = 0; count < 398; count += 1) {
    world.keycloak.add(`person-${count}`);
  }
  assert.equal((await accountsOf(world)).length, 400);
});

test("only id, name, lock and time of an account are kept", async () => {
  const [anna, bert] = await accountsOf(new World());
  assert.deepEqual(Object.keys(anna), ["id", "name", "locked", "created"]);
  assert.deepEqual([anna.name, anna.locked, bert.locked], ["anna", false, true]);
});

test("a wrong secret stops the run", async () => {
  await assert.rejects(accountsOf(new World(), { secret: "wrong" }), { status: 401 });
});
