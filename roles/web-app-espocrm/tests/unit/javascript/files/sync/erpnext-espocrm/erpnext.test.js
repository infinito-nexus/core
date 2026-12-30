"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { instant, refuses, withMain } = require("../../../../../../files/javascript/sync/erpnext-espocrm/erpnext");
const { World } = require("./_world");

const COUNTRIES = new Set(["Germany"]);
const PLACE = { street: "Way 1", town: "Berlin", country: "Germany", phone: "" };

test("a time of the site is the same moment everywhere, in summer and in winter", () => {
  assert.equal(new Date(instant("2026-07-01 12:00:00.250000", "Europe/Berlin")).toISOString(), "2026-07-01T10:00:00.250Z");
  assert.equal(new Date(instant("2026-12-29 12:00:00.250000", "Europe/Berlin")).toISOString(), "2026-12-29T11:00:00.250Z");
  assert.equal(new Date(instant("2026-03-29 03:30:00.000000", "Europe/Berlin")).toISOString(), "2026-03-29T01:30:00.000Z");
  assert.equal(new Date(instant("2026-12-29 01:00:00.000000", "America/New_York")).toISOString(), "2026-12-29T06:00:00.000Z");
});

test("a site without a time zone ends the run instead of guessing who was last", async () => {
  const world = new World();
  world.erpnext.zone = null;
  world.erpnext.customer("Garden");
  await assert.rejects(world.plan(), /no time zone/);
});

test("the address the customer names comes first, then the preferred one, then the oldest, never a disabled one", async () => {
  const world = new World();
  const customer = world.erpnext.customer("Garden");
  const town = async () => (await world.rules.read(world.context)).company.lefts[0].values.town;
  assert.equal(await town(), "");
  world.erpnext.address(customer, { city: "Gone", disabled: 1 });
  world.erpnext.address(customer, { city: "Oldest" });
  assert.equal(await town(), "Oldest");
  world.erpnext.address(customer, { city: "Preferred", is_primary_address: 1 });
  assert.equal(await town(), "Preferred");
  const named = world.erpnext.address(customer, { city: "Named" });
  world.erpnext.change(customer, { customer_primary_address: named.name });
  assert.equal(await town(), "Named");
});

test("no address of a request holds the id of a contact, which is the name of a person", async () => {
  const world = new World();
  const customer = world.erpnext.customer("Garden");
  world.erpnext.linked("Contact", customer, { first_name: "Dora", last_name: "Doe" });
  await world.settle();
  world.later(() => world.espocrm.change(world.contacts[0], { phoneNumber: "+4930123456" }));
  await world.settle();
  assert.equal(world.people[0].phone, "+4930123456");
  assert.doesNotMatch(world.calls.map(({ path }) => path).join("\n"), /Dora|Doe/);
});

test("an address needs street, town and a known country before anything goes into it", () => {
  const none = { values: { street: "", town: "", country: "", phone: "" } };
  assert.deepEqual(Object.keys(refuses("company", none, { town: "Berlin", phone: "+49301" }, COUNTRIES)), ["town", "phone"]);
  assert.deepEqual(refuses("company", none, PLACE, COUNTRIES), {});
  assert.deepEqual(Object.keys(refuses("company", none, { ...PLACE, country: "Atlantis" }, COUNTRIES)), ["street", "town", "country", "phone"]);
  assert.deepEqual(refuses("company", none, { name: "Garden" }, COUNTRIES), {});
});

test("an address that exists takes everything but what would break it", () => {
  const some = { address: "Garden-Billing", values: PLACE };
  assert.deepEqual(Object.keys(refuses("company", some, { town: "", phone: "+49301", country: "Atlantis" }, COUNTRIES)), ["town", "country"]);
});

test("the main row changes, a missing one is added and an emptied one goes", () => {
  const rows = [{ phone: "1" }, { phone: "2", is_primary_mobile_no: 1 }];
  const flags = ["is_primary_phone", "is_primary_mobile_no"];
  assert.deepEqual(withMain(rows, "phone", flags, "3"), [{ phone: "1" }, { phone: "3", is_primary_mobile_no: 1 }]);
  assert.deepEqual(withMain([{ phone: "1" }], "phone", flags, "3"), [{ phone: "1" }, { phone: "3", is_primary_phone: 1 }]);
  assert.deepEqual(withMain(rows, "phone", flags, ""), [{ phone: "1" }]);
});
