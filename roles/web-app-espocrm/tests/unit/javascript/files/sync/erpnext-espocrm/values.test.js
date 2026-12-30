"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { countryNames, mail, phone, street, text, vat } = require("../../../../../../files/javascript/sync/erpnext-espocrm/values");

test("two spellings of one phone number are the same", () => {
  ["+49 30 123-456", "0049 (30) 123.456", "+49 (0)30 123456", "+4930123456"].forEach((written) => assert.equal(phone(written), "+4930123456"));
});

test("a number without its country code or with an extension is not made up", () => {
  assert.equal(phone("030 123456"), "030123456");
  assert.equal(phone("+49 30 123456 ext. 7"), "+49 30 123456 ext. 7");
  assert.equal(phone(null), "");
});

test("a street keeps its first line and puts the rest into one", () => {
  assert.equal(street("Way 1\r\nBack house\n\n3rd floor"), "Way 1\nBack house, 3rd floor");
  assert.equal(street("Way 1", null), "Way 1");
  assert.equal(street("Way 1", "Back house, 3rd floor"), street("Way 1\nBack house\n3rd floor"));
  assert.equal(street(null, undefined), "");
});

test("a country is known by its name and by its code", () => {
  const country = countryNames([{ name: "Germany", code: "de" }]);
  assert.deepEqual(["DE", " germany ", "Atlantis", null].map(country), ["Germany", "Germany", "Atlantis", ""]);
});

test("blanks and capitals make no difference where they mean nothing", () => {
  assert.equal(text("  Garden   and Park "), "Garden and Park");
  assert.equal(mail(" Dora@Garden.Example "), "dora@garden.example");
  assert.equal(vat("de 123.456-789"), "DE123456789");
});
