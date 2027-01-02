"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PublicError, SETTINGS, World } = require("./_world");

const PLACE = {
  billingAddressStreet: "Way 1\nBack house",
  billingAddressCity: "Berlin",
  billingAddressPostalCode: "10115",
  billingAddressCountry: "DE",
  phoneNumber: "+493012345678",
  emailAddress: "office@garden.example",
};

async function joined() {
  const world = new World();
  const company = world.espocrm.company("Garden", PLACE);
  const contact = world.espocrm.contact(company, "Doe", { firstName: "Dora", phoneNumber: "+4917012345678", emailAddress: "dora@garden.example" });
  await world.settle();
  return { world, company, contact, customer: world.customers[0], address: world.addresses[0], person: world.people[0] };
}

test("a company of EspoCRM and its contact exist once in ERPNext with name, address, phone and mail", async () => {
  const { world, company, contact, customer, address, person } = await joined();
  assert.deepEqual([world.customers.length, world.addresses.length, world.people.length], [1, 1, 1]);
  assert.deepEqual([customer.customer_name, customer.customer_type], ["Garden", "Company"]);
  assert.deepEqual(
    [address.address_line1, address.address_line2, address.city, address.pincode, address.country, address.phone, address.email_id],
    ["Way 1", "Back house", "Berlin", "10115", "Germany", "+493012345678", "office@garden.example"],
  );
  assert.deepEqual([person.first_name, person.last_name, person.phone, person.email_id], ["Dora", "Doe", "+4917012345678", "dora@garden.example"]);
  assert.deepEqual([customer.espocrm_number, company.erpnextNumber], [company.id, customer.name]);
  assert.deepEqual([person.espocrm_number, contact.erpnextNumber], [contact.id, person.name]);
  assert.equal(company.billingAddressCountry, "DE");
});

test("a customer of ERPNext and its contact exist once in EspoCRM", async () => {
  const world = new World();
  const customer = world.erpnext.customer("Forest");
  world.erpnext.address(customer, { phone: "+49 (0)228 123-4567", email_id: "Info@Forest.example" });
  world.erpnext.linked("Contact", customer, {
    first_name: "Emil",
    phone_nos: [{ phone: "0049 171 7654321", is_primary_mobile_no: 1 }],
    email_ids: [{ email_id: "emil@forest.example" }],
  });
  await world.settle();
  const [company] = world.companies;
  const [contact] = world.contacts;
  assert.deepEqual([world.companies.length, world.contacts.length], [1, 1]);
  assert.deepEqual(
    [company.name, company.billingAddressStreet, company.billingAddressCity, company.phoneNumber, company.emailAddress],
    ["Forest", "Tree 2", "Bonn", "+492281234567", "info@forest.example"],
  );
  assert.deepEqual([contact.accountId, contact.lastName, contact.phoneNumber, contact.emailAddress], [company.id, "Emil", "+491717654321", "emil@forest.example"]);
});

test("after a run neither application is written to again", async () => {
  const { world } = await joined();
  const { writes } = world;
  world.later(() => {}, 60);
  assert.deepEqual(await world.plan(), []);
  assert.equal(await world.run(), 0);
  assert.equal(world.writes, writes);
});

test("a change goes over in both directions, field by field", async () => {
  const { world, company, address, contact, person } = await joined();
  world.later(() => world.erpnext.change(address, { city: "Potsdam" }));
  world.later(() => world.espocrm.change(company, { phoneNumber: "+4930999999" }));
  world.later(() => world.espocrm.change(contact, { firstName: "Theodora", emailAddress: "" }));
  await world.settle();
  assert.deepEqual([company.billingAddressCity, company.phoneNumber], ["Potsdam", "+4930999999"]);
  assert.deepEqual([address.city, address.phone], ["Potsdam", "+4930999999"]);
  assert.deepEqual([person.first_name, person.last_name, person.email_id], ["Theodora", "Doe", ""]);
});

test("when both sides changed a field, the entry saved last wins, whatever time zone ERPNext writes in", async () => {
  const { world, company, address } = await joined();
  world.later(() => world.espocrm.change(company, { billingAddressCity: "Older" }));
  world.later(() => world.erpnext.change(address, { city: "Newer" }));
  await world.settle();
  assert.equal(company.billingAddressCity, "Newer");
  world.later(() => world.erpnext.change(address, { city: "Older" }));
  world.later(() => world.espocrm.change(company, { billingAddressCity: "Newest" }));
  await world.settle();
  assert.equal(address.city, "Newest");
});

/** @returns {object} the same as `joined`, with an address that both sides changed, EspoCRM last */
async function moved(name) {
  const entries = await joined();
  const { world, company, address } = entries;
  world.later(() => world.erpnext.change(address, { city: "Older" }));
  world.later(() => world.espocrm.change(company, { name, billingAddressCity: "Newer" }));
  return entries;
}

test("the entry saved last still wins after a run that ended between the name and the address", async () => {
  const { world, company, customer, address } = await moved("Garden and Park");
  world.later(() => Object.assign(world, { failing: ({ json }) => json?.doctype === "Address" }));
  await assert.rejects(world.run(), PublicError);
  assert.deepEqual([customer.customer_name, address.city], ["Garden and Park", "Older"]);
  world.later(() => Object.assign(world, { failing: () => false }));
  await world.settle();
  assert.deepEqual([address.city, company.billingAddressCity, company.name], ["Newer", "Newer", "Garden and Park"]);
});

test("a new name in ERPNext says nothing about the age of the address", async () => {
  const { world, company, customer, address } = await moved("Garden");
  world.later(() => world.erpnext.change(customer, { customer_name: "Garden and Park" }));
  await world.settle();
  assert.deepEqual([address.city, company.name], ["Newer", "Garden and Park"]);
});

for (const former of [false, true]) {
  test(`another main address chosen in ERPNext counts from the moment of the choice${former ? ", also for a pair of the former version" : ""}`, async () => {
    const { world, company, customer, address } = await joined();
    const second = world.erpnext.address(customer, { address_line1: "Harbour 9", city: "Hamburg", pincode: "20457" });
    await world.settle();
    if (former) {
      const [{ left, right, known }] = await world.state.pairs("company");
      const marks = Object.entries(known).filter(([name]) => name !== "address");
      await world.state.savePair("company", { left, right, known: Object.fromEntries(marks) });
    }
    world.later(() => world.espocrm.change(company, { billingAddressCity: "Potsdam" }));
    world.later(() => world.erpnext.change(customer, { customer_primary_address: second.name }));
    await world.settle();
    assert.deepEqual([second.address_line1, second.city, second.pincode], ["Harbour 9", "Hamburg", "20457"]);
    assert.deepEqual([company.billingAddressStreet, company.billingAddressCity, company.billingAddressPostalCode], ["Harbour 9", "Hamburg", "20457"]);
    assert.notEqual(address.city, "Hamburg");
  });
}

test("the same VAT number joins two companies, whatever they are called", async () => {
  const world = new World();
  const customer = world.erpnext.customer("Lake", { tax_id: "DE 123 456 789" });
  const company = world.espocrm.company("Lake Limited", { vatNumber: "de123456789" });
  await world.settle();
  assert.deepEqual([customer.espocrm_number, company.erpnextNumber], [company.id, customer.name]);
  assert.deepEqual([world.customers.length, world.companies.length], [1, 1]);
});

test("two companies with the same name are listed and neither joined nor created", async () => {
  const world = new World();
  world.erpnext.customer("River");
  const company = world.espocrm.company("RIVER");
  assert.deepEqual(await world.listed(), [`Not joined: customer River and company ${company.id} look like the same one and share no number`]);
  assert.equal(await world.run(), 0);
  assert.equal(world.writes, 0);
});

test("a person joins such a pair by its number, or has a new one created", async () => {
  const world = new World();
  const river = world.erpnext.customer("River");
  const same = world.espocrm.company("River");
  world.erpnext.customer("Hill");
  const other = world.espocrm.company("Hill", { erpnextNumber: "New" });
  world.espocrm.change(same, { erpnextNumber: "River" });
  await world.run();
  assert.equal(river.espocrm_number, same.id);
  assert.equal(other.erpnextNumber, "Hill - 1");
  assert.deepEqual(world.customers.map(({ name }) => name), ["River", "Hill", "Hill - 1"]);
});

test("two contacts of a company with the same name or mail are listed without a name of a person", async () => {
  const { world, company, customer } = await joined();
  world.erpnext.linked("Contact", customer, { first_name: "Ida", last_name: "Roe" });
  const contact = world.espocrm.contact(company, "Roe", { firstName: "Ida" });
  const listed = await world.listed();
  assert.equal(listed.length, 1);
  assert.match(listed[0], new RegExp(`^Not joined: contact \\S+ of customer Garden and contact ${contact.id} look like`));
  assert.doesNotMatch(JSON.stringify(await world.plan()), /Ida|Roe/);
});

test("a contact of the same name at another company is no doubt", async () => {
  const { world } = await joined();
  const forest = world.espocrm.company("Forest");
  world.espocrm.contact(forest, "Doe", { firstName: "Dora" });
  await world.settle();
  assert.equal(world.people.length, 2);
});

test("a run that ended between the new entry and its number creates no second one", async () => {
  const world = new World();
  world.espocrm.company("Garden", PLACE);
  world.failing = ({ app, method }) => app === world.espocrm && method === "PUT";
  await assert.rejects(world.run());
  world.failing = () => false;
  await world.settle();
  assert.equal(world.customers.length, 1);
});

test("a run that ended before the entry it copies was read again finds what it created", async () => {
  const world = new World();
  const company = world.espocrm.company("Garden");
  const [action] = await world.plan();
  world.erpnext.customer("Garden", { espocrm_number: company.id });
  await world.rules.apply(action, world.context);
  assert.equal(world.customers.length, 1);
  assert.equal(company.erpnextNumber, "Garden");
});

test("what is deleted on one side stays on the other and does not come back", async () => {
  const { world, company, person } = await joined();
  world.erpnext.delete("Contact", person);
  await world.settle();
  assert.deepEqual([world.people.length, world.contacts.length], [0, 1]);
  world.espocrm.delete("Account", company);
  await world.settle();
  assert.deepEqual([world.customers.length, world.companies.length], [1, 0]);
  assert.deepEqual(await world.plan(), []);
});

const losses = {
  deleted: (world, address) => world.erpnext.delete("Address", address),
  disabled: (world, address) => world.erpnext.change(address, { disabled: 1 }),
};
for (const [loss, lose] of Object.entries(losses)) {
  test(`an address ${loss} in ERPNext stays in EspoCRM, and a change there makes a new one`, async () => {
    const { world, company, customer, address } = await joined();
    const before = { ...company };
    world.later(() => lose(world, address));
    await world.settle();
    assert.deepEqual([company, await world.plan()], [before, []]);

    world.later(() => world.erpnext.change(customer, { customer_name: "Garden and Park" }));
    world.later(() => world.espocrm.change(company, { billingAddressCity: "Potsdam" }));
    await world.settle();
    const { address_line1: street, city, pincode, phone } = world.addresses.at(-1);
    assert.deepEqual([street, city, pincode, phone], [address.address_line1, "Potsdam", address.pincode, address.phone]);
    assert.deepEqual([company.name, company.billingAddressStreet, company.phoneNumber], ["Garden and Park", before.billingAddressStreet, before.phoneNumber]);
  });
}

for (const own of [null, "+493012345678"]) {
  test(`a disabled address stays in EspoCRM, which never took its phone and holds ${own ? "another" : "none"}`, async () => {
    const world = new World();
    const company = world.espocrm.company("Forest", { ...PLACE, phoneNumber: own });
    const customer = world.erpnext.customer("Forest", { espocrm_number: company.id });
    world.later(() => world.erpnext.address(customer, { phone: "030 7654321" }));
    await world.settle();
    const before = { ...company };
    world.later(() => world.erpnext.change(world.addresses[0], { disabled: 1 }));
    await world.settle();
    assert.deepEqual([company, world.addresses.map(({ disabled }) => disabled)], [before, [1]]);

    world.later(() => world.espocrm.change(company, { phoneNumber: "+4922812345" }));
    await world.settle();
    assert.deepEqual(world.addresses.map(({ phone }) => phone), ["030 7654321", "+4922812345"]);
  });
}

test("an address of EspoCRM that is disabled right after the run that made it in ERPNext stays in EspoCRM", async () => {
  const world = new World();
  const company = world.espocrm.company("Garden", PLACE);
  await world.run();
  const before = { ...company };
  world.later(() => world.erpnext.change(world.addresses[0], { disabled: 1 }));
  await world.settle();
  assert.deepEqual([company, world.addresses.length], [before, 1]);
});

test("an entry that vanishes during a run stops nothing", async () => {
  const { world, company, address } = await joined();
  world.erpnext.change(address, { city: "Potsdam" });
  const [action] = await world.plan();
  world.espocrm.delete("Account", company);
  await world.rules.apply(action, world.context);
  assert.match(world.logged[0], /gone/);
});

test("a renamed customer stays joined", async () => {
  const { world, company, customer, address } = await joined();
  world.later(() => world.erpnext.rename(customer, "Garden and Park"));
  await world.settle();
  assert.deepEqual([company.erpnextNumber, company.name], ["Garden and Park", "Garden and Park"]);
  assert.deepEqual((await world.state.pairs("company")).map(({ left }) => left), ["Garden and Park"]);
  world.later(() => world.espocrm.change(company, { billingAddressCity: "Potsdam" }));
  await world.settle();
  assert.equal(address.city, "Potsdam");
});

test("a private customer, a disabled one and a contact without a company stay where they are", async () => {
  const world = new World();
  world.erpnext.customer("Dora Doe", { customer_type: "Individual" });
  world.erpnext.customer("Closed", { disabled: 1 });
  world.espocrm.contact(null, "Alone");
  assert.deepEqual(await world.plan(), []);
});

test("only companies of the chosen types are created in ERPNext", async () => {
  const world = new World({ settings: { types: ["Customer"] } });
  world.espocrm.company("Garden", { type: "Customer" });
  const press = world.espocrm.company("Press", { type: "Partner" });
  world.espocrm.contact(press, "Doe");
  await world.settle();
  assert.deepEqual(world.customers.map(({ name }) => name), ["Garden"]);
  assert.equal(world.people.length, 0);
});

test("a value the other side cannot store is listed and the rest goes over", async () => {
  const world = new World();
  const customer = world.erpnext.customer("Forest");
  world.erpnext.address(customer, { phone: "0228 1234567" });
  const company = world.espocrm.company("Garden", { phoneNumber: "+493012345678" });
  await world.settle();
  assert.equal(world.companies.find(({ name }) => name === "Forest").billingAddressCity, "Bonn");
  assert.deepEqual((await world.listed()).toSorted(), [
    "The phone of company e1 does not go to ERPNext: an address in ERPNext needs a street",
    "The phone of customer Forest does not go to EspoCRM: EspoCRM needs a number with its country code",
  ]);
  world.later(() => world.espocrm.change(company, { ...PLACE, billingAddressCountry: "Atlantis" }));
  assert.match((await world.listed()).join("\n"), /ERPNext does not know the country/);
  world.later(() => world.espocrm.change(company, PLACE));
  await world.settle();
  assert.equal(world.addresses.find(({ links }) => links[0].link_name === "Garden").phone, "+493012345678");
});

test("the main number and the main mail change and the others stay", async () => {
  const { world, contact, person } = await joined();
  world.erpnext.change(person, {
    phone_nos: [...person.phone_nos, { phone: "+4930555555" }],
    email_ids: [...person.email_ids, { email_id: "private@example.org" }],
  });
  world.later(() => world.espocrm.change(contact, { phoneNumber: "+4917100000000", emailAddress: "new@garden.example" }));
  await world.settle();
  assert.deepEqual(person.phone_nos.map(({ phone }) => phone), ["+4917100000000", "+4930555555"]);
  assert.deepEqual(person.email_ids.map(({ email_id: mail }) => mail), ["new@garden.example", "private@example.org"]);
});

test("bank data, prices and invoices are neither asked for nor sent", async () => {
  const { world } = await joined();
  const asked = JSON.stringify(world.calls.map(({ path, query, json }) => [path, [...query], json]));
  assert.doesNotMatch(asked, /bank|price|credit|invoice|payment/i);
});

test("the state holds no value of an entry", async () => {
  const { world } = await joined();
  const kept = JSON.stringify([(await world.state.pairs("company")).map(({ known }) => known), await world.state.pairs("contact")]);
  assert.doesNotMatch(kept, /Garden|Berlin|Dora|\+49/);
});

test("no name of a private person reaches the page of the runs", async () => {
  const world = new World();
  const dora = world.erpnext.customer("Dora Doe", { customer_type: "Individual" });
  world.erpnext.linked("Contact", dora, { first_name: "Dora", last_name: "Doe", espocrm_number: "nobody" });
  const company = world.espocrm.company("Dora Doe");
  const shown = async () => (await world.plan()).map(({ key, text }) => `${key}\n${text}`);
  const lines = await shown();
  assert.match(lines[0], /Not joined: private customer [\w-]{8} and company e1 look like the same one/);
  assert.match(lines[1], /The number in contact [\w-]{8} of private customer [\w-]{8} does not exist in EspoCRM/);
  assert.doesNotMatch(lines.join("\n"), /Dora|Doe/);
  world.later(() => world.espocrm.change(company, { erpnextNumber: dora.name }));
  assert.doesNotMatch((await shown()).join("\n"), /Dora|Doe/);
});

test("a contact deleted in ERPNext is not made again and not reported as unknown", async () => {
  const { world, person } = await joined();
  world.erpnext.delete("Contact", person);
  assert.deepEqual(await world.plan(), []);
});

test("nothing is written while the settings ask for a trial", async () => {
  const world = new World({ settings: { dry_run: true } });
  world.espocrm.company("Garden", PLACE);
  assert.deepEqual((await world.plan()).map(({ text }) => text), ["Create company e1 in ERPNext"]);
  assert.equal(await world.run(), 0);
  assert.equal(world.writes, 0);
});

test("a missing setting is named before anything is read", () => {
  const world = new World();
  assert.throws(() => world.rules.check({ ...SETTINGS, mark_key: "", erpnext: { url: "https://shop.example" } }), (error) => {
    assert.ok(error instanceof PublicError);
    assert.equal(error.message, "Missing settings: erpnext.token, mark_key");
    return true;
  });
  assert.doesNotThrow(() => world.rules.check(SETTINGS));
});
