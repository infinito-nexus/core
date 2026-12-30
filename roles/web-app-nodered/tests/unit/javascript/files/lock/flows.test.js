"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { MAIL_NODE, reviewed, settingsNode } = require("../../../../../files/javascript/lock/flows");

const SYNCS = [{ id: "a-b", interval: 60 }, { id: "c-d", interval: 300 }];
const MAIL = { host: "mail", port: 465, secure: true, authenticated: false };

test("each sync gets a tab of its own with its own interval", () => {
  const flows = reviewed(SYNCS, null);
  const ids = flows.map((node) => node.id);
  assert.equal(new Set(ids).size, ids.length);
  assert.deepEqual(flows.filter((node) => node.type === "tab").map((node) => node.id), ["a-b-tab", "c-d-tab"]);
  assert.deepEqual(flows.filter((node) => node.repeat).map((node) => node.repeat), ["60", "300"]);
  assert.ok(SYNCS.every(({ id }) => flows.some((node) => node.id === settingsNode(id) && node.sync === id)));
});

test("no placeholder of a template is left over", () => {
  assert.doesNotMatch(JSON.stringify(reviewed(SYNCS, MAIL)), /\{\{\w+\}\}|undefined/);
});

test("every wire ends at a node of the same tab", () => {
  const flows = reviewed(SYNCS, MAIL);
  const tab = new Map(flows.map((node) => [node.id, node.z]));
  const wires = flows.flatMap((node) => (node.wires ?? []).flat().map((target) => [node.z, tab.get(target)]));
  assert.ok(wires.length > 0);
  assert.ok(wires.every(([from, to]) => from === to));
});

test("a mail that left and one that did not both reach the node that keeps the books", () => {
  const watching = reviewed(SYNCS, MAIL).filter((node) => node.scope?.includes(MAIL_NODE));
  assert.deepEqual(watching.map((node) => node.type).sort(), ["catch", "complete"]);
  const types = new Map(reviewed(SYNCS, MAIL).map((node) => [node.id, node.type]));
  assert.ok(watching.every(({ wires }) => types.get(wires[0][0]) === "sync mailed"));
});

test("without a mail server there is no node that sends mail", () => {
  assert.equal(reviewed(SYNCS, null).some((node) => node.id === MAIL_NODE), false);
  const node = reviewed(SYNCS, MAIL).find(({ id }) => id === MAIL_NODE);
  assert.deepEqual([node.server, node.port, node.secure], ["mail", "465", true]);
});
