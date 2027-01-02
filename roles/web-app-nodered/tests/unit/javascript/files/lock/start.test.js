"use strict";

const assert = require("node:assert/strict");
const { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const { deploy } = require("../../../../../files/javascript/lock/deploy");
const { reviewed, tidy } = require("../../../../../files/javascript/lock/start");

const now = new Date(0);
const ORDER = {
  expected: ["a-b"],
  install: { id: "a-b", files: { "index.js": "module.exports = () => ({ check() {} });" }, settings: { interval_seconds: 300, password: "p" } },
};

function folder(context) {
  const data = mkdtempSync(join(tmpdir(), "nodered-"));
  context.after(() => rmSync(data, { recursive: true, force: true }));
  mkdirSync(join(data, "node_modules"));
  return data;
}

/** @returns {object} a data folder with the two files Node-RED keeps its flows in, and what deploys and changes them */
function deployed(context) {
  const data = folder(context);
  const path = (name) => join(data, name);
  const flows = () => {
    try {
      return JSON.parse(readFileSync(path("flows.json"), "utf8"));
    } catch {
      return [];
    }
  };
  const engine = { writes: 0, killed: false };
  const admin = {
    read: async () => ({ flows: flows(), rev: String(engine.writes) }),
    async write(nodes) {
      engine.writes += 1;
      const credentials = Object.fromEntries(nodes.filter((node) => node.credentials).map((node) => [node.id, node.credentials]));
      writeFileSync(path("flows_cred.json"), JSON.stringify(credentials));
      writeFileSync(path("flows.json"), JSON.stringify(nodes.map(({ credentials: hidden, ...node }) => node)));
      assert.ok(!engine.killed, "killed");
    },
  };
  const run = (changes = {}) =>
    deploy(ORDER, { admin, data, secret: "key", open: false, mail: null, takeOver: async () => {}, now: () => now, ...changes });
  return { engine, flows, path, run, runs: () => reviewed(data) };
}

const CHANGES = {
  "a changed node": ({ flows, path }) => writeFileSync(path("flows.json"), JSON.stringify(flows().map((node) => ({ ...node, name: "mine" })))),
  "a node of a tab that does not exist": ({ flows, path }) =>
    writeFileSync(path("flows.json"), JSON.stringify([...flows(), { id: "mine", type: "inject", z: "nowhere", once: true }])),
  "a node with the id of a reviewed tab": ({ flows, path }) =>
    writeFileSync(path("flows.json"), JSON.stringify([{ ...flows().find(({ type }) => type === "tab"), type: "function", initialize: "theirs" }, ...flows()])),
  "other credentials": ({ path }) => writeFileSync(path("flows_cred.json"), "{}"),
  "a file nobody can read": ({ path }) => writeFileSync(path("flows.json"), "[{"),
  "no flows at all": ({ path }) => rmSync(path("flows.json")),
};

test("the flows of the last deploy may start, and so may an empty Node-RED", async (context) => {
  const { run, runs } = deployed(context);
  assert.equal(runs(), true);
  await run();
  assert.equal(runs(), true);
});

for (const [words, change] of Object.entries(CHANGES)) {
  test(`${words} may not start, and the next deploy with the lock closed writes the reviewed flows`, async (context) => {
    const world = deployed(context);
    await world.run();
    change(world);
    assert.equal(world.runs(), false);
    await world.run();
    assert.deepEqual([world.engine.writes, world.runs()], [2, true]);
  });
}

test("a file that holds no list of nodes may not start", async (context) => {
  const { path, run, runs } = deployed(context);
  await run();
  for (const text of ["{}", "null", "[null]", '"flows"']) {
    writeFileSync(path("flows.json"), text);
    assert.equal(runs(), false, text);
  }
});

test("the flows of a deploy that broke off after it wrote them may start when nothing else changed", async (context) => {
  const { engine, run, runs } = deployed(context);
  await run();
  engine.killed = true;
  await assert.rejects(run({ mail: { host: "mail", port: 465, secure: true, authenticated: false, from: "f", to: "t" } }), /killed/);
  assert.deepEqual([engine.writes, runs()], [2, true]);
});

test("a sign-in from before the start counts no longer, whether the lock is open or closed", (context) => {
  const data = folder(context);
  [true, false].forEach((open) => {
    writeFileSync(join(data, ".sessions.json"), '{"token":{"scope":["*"]}}');
    assert.equal(tidy(data, { open, now }), null);
    assert.equal(existsSync(join(data, ".sessions.json")), false);
  });
});

test("with the lock closed no program a person left is loaded, and it is kept for a look", (context) => {
  const data = folder(context);
  mkdirSync(join(data, "nodes"));
  writeFileSync(join(data, "nodes", "left.js"), "theirs");
  assert.equal(tidy(data, { open: true, now }), null);
  assert.equal(existsSync(join(data, "nodes", "left.js")), true);

  const saved = tidy(data, { open: false, now });
  assert.equal(existsSync(join(data, "nodes")), false);
  assert.equal(readFileSync(join(saved, "nodes", "left.js"), "utf8"), "theirs");
  assert.deepEqual(readdirSync(saved), ["nodes"]);
  assert.equal(tidy(data, { open: false, now }), null);
});
