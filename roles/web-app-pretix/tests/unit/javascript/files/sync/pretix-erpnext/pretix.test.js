"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { world } = require("./_world");

test("no name, address or secret of a buyer is asked for, and none arrives", async () => {
  const both = world();
  both.shop.sell("AAAAA", ["ticket"]);
  const entries = await both.rules.read(both.context);

  assert.equal(entries.length, 1);
  assert.doesNotMatch(JSON.stringify(entries), /Secret Person|ticket-secret|buyer@example/);
  const asked = both.calls.flatMap(({ query }) => query.getAll("include"));
  assert.ok(asked.length > 0);
  assert.deepEqual(asked.filter((field) => /name|email|secret|phone|address|answers|comment|url/.test(field)), []);
});

test("all pages are read, and the token goes only to Pretix itself", async () => {
  const both = world();
  ["AAAAA", "BBBBB", "CCCCC"].forEach((code) => both.later(() => both.shop.sell(code, ["ticket"])));

  assert.equal((await both.rules.read(both.context)).length, 3);
  assert.deepEqual([...new Set(both.calls.map(({ app }) => app))], [both.shop]);
});

test("an order that changes while the pages are read pushes no other order out of the list", async () => {
  const both = world();
  const [first] = ["AAAAA", "BBBBB", "CCCCC", "DDDDD"].map((code) => both.later(() => both.shop.sell(code, ["ticket"])));
  both.shop.between = (page) => page === 1 && both.shop.add(first, "book");

  await both.later(() => both.run(), 60);
  both.shop.between = () => {};
  await both.later(() => both.run(), 60);
  const kept = (await both.state.pairs("order")).map(({ left }) => left.split("-").at(-1));
  assert.deepEqual(kept.sort(), ["AAAAA", "BBBBB", "CCCCC", "DDDDD"]);
});

test("a product keeps its variation and speaks the language of the platform, else the one it has", async () => {
  const both = world();
  both.shop.sell("AAAAA", ["ticket", "meal", "concert"]);
  const names = async () => (await both.rules.read(both.context))[0].now.lines.map(({ name }) => name);

  assert.deepEqual(await names(), ["Ticket", "Essen, Vegan", "Product 5"]);
  both.settings.pretix.language = "de";
  assert.deepEqual(await names(), ["Karte", "Essen, Vegan", "Product 5"]);
});
