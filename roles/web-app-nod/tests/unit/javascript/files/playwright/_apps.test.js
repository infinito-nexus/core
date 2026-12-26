const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const { accountsOf } = require(path.resolve(__dirname, "../../../../e2e/playwright/_apps.js"));

const CATALOGUE = { slug: "n8n", name: "n8n", direct: true, status: "disconnected" };
const ACCOUNT = { slug: "n8n", name: "n8n", status: "connected", accountName: "n8n:5678" };
const OTHER = { slug: "gmail", name: "Gmail", status: "connected", accountName: "someone" };

test("the entry of the catalogue beside a connected account is no second account", () => {
  assert.deepEqual(accountsOf([CATALOGUE, ACCOUNT, OTHER], "n8n"), [ACCOUNT]);
});

test("an app without an account has none, though the catalogue lists it", () => {
  assert.deepEqual(accountsOf([CATALOGUE, OTHER], "n8n"), []);
});

test("an account that lost its sign-in and a second account both stay visible", () => {
  const lost = { ...ACCOUNT, status: "disconnected" };
  assert.deepEqual(accountsOf([CATALOGUE, lost, ACCOUNT], "n8n"), [lost, ACCOUNT]);
});
