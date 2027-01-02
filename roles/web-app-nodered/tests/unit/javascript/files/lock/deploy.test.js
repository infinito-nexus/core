"use strict";

const assert = require("node:assert/strict");
const { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const { deploy } = require("../../../../../files/javascript/lock/deploy");

const settings = { interval_seconds: 300, stale_seconds: 900, dry_run: false, password: "hidden" };
const RULES = "module.exports = () => ({ check() {} });";
const PASSWORDS = "the settings and passwords of the nodes";
const mail = { host: "mail", port: 465, secure: true, authenticated: true, username: "u", password: "w", from: "f", to: "t" };
const handedOver = (id, changes = {}) => ({ id, files: { "index.js": RULES }, settings, ...changes });

function world(context) {
  const data = mkdtempSync(join(tmpdir(), "nodered-"));
  context.after(() => rmSync(data, { recursive: true, force: true }));
  const file = join(data, "flows_cred.json");
  const engine = { flows: [], rev: "0", writes: [], credentials: {} };
  const keepCredentials = (credentials) => {
    if (JSON.stringify(credentials) !== JSON.stringify(engine.credentials)) {
      engine.credentials = credentials;
      writeFileSync(file, JSON.stringify({ $: Buffer.from(JSON.stringify(credentials)).toString("base64") }));
    }
  };
  const admin = {
    read: async () => structuredClone({ flows: engine.flows, rev: engine.rev }),
    write: async (flows, rev) => {
      assert.equal(rev, engine.rev);
      engine.writes.push(structuredClone(flows));
      engine.flows = flows.map(({ credentials, ...node }) => node);
      engine.rev = String(engine.writes.length);
      const pairs = flows.map((node) => [node.id, node.credentials ?? engine.credentials[node.id]]);
      keepCredentials(Object.fromEntries(pairs.filter(([, value]) => value)));
    },
  };
  const run = (order, changes = {}) =>
    deploy(
      { install: null, ...order },
      { admin, data, secret: "key", open: false, mail: null, takeOver: async () => {}, now: () => new Date(0), ...changes },
    );
  const person = (work) => {
    engine.flows = work(engine.flows);
  };
  const settingsOf = (id) => JSON.parse(engine.credentials[`${id}-run`].config);
  return { admin, data, engine, file, keepCredentials, person, run, settingsOf };
}

const byId = (flows, id) => flows.find((node) => node.id === id);
const renamed = (flows) => flows.map((node) => (node.id === "a-b-run" ? { ...node, name: "mine" } : node));

test("a sync that is handed over gets its files, its flow and its settings as a credential", async (context) => {
  const { data, engine, run, settingsOf } = world(context);
  const result = await run({ expected: ["a-b"], install: handedOver("a-b") });
  assert.deepEqual([result.changed, result.active], [true, ["a-b"]]);
  assert.equal(readFileSync(join(data, "syncs", "a-b", "index.js"), "utf8"), RULES);
  assert.equal(byId(engine.flows, "a-b-timer").repeat, "300");
  assert.deepEqual(settingsOf("a-b"), settings);
  assert.doesNotMatch(readFileSync(join(data, "lock", "base.json"), "utf8"), /hidden/);
});

test("the same deploy once more changes nothing", async (context) => {
  const { engine, run } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") });
  assert.equal((await run({ expected: ["a-b"], install: handedOver("a-b") })).changed, false);
  assert.equal((await run({ expected: ["a-b"] })).changed, false);
  assert.equal(engine.writes.length, 1);
});

test("new files and new settings reach a running sync", async (context) => {
  const { engine, run, settingsOf } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") });
  await run({ expected: ["a-b"], install: handedOver("a-b", { files: { "index.js": `${RULES}\n` } }) });
  await run({ expected: ["a-b"], install: handedOver("a-b", { settings: { ...settings, password: "other" } }) });
  assert.deepEqual([engine.writes.length, settingsOf("a-b").password], [3, "other"]);
});

test("a sync that is switched off loses its flow and its files", async (context) => {
  const { data, engine, run } = world(context);
  await run({ expected: ["a-b", "c-d"], install: handedOver("a-b") });
  await run({ expected: ["a-b", "c-d"], install: handedOver("c-d") });
  const result = await run({ expected: ["c-d"] });
  assert.deepEqual(result.active, ["c-d"]);
  assert.equal(existsSync(join(data, "syncs", "a-b")), false);
  assert.equal(byId(engine.flows, "a-b-tab"), undefined);
  assert.notEqual(byId(engine.flows, "c-d-tab"), undefined);
});

test("a sync that is switched off stops with the lock open too, and what a person changed in it is saved first", async (context) => {
  const { engine, person, run } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") }, { open: true });
  person(renamed);
  const result = await run({ expected: [] }, { open: true });
  assert.deepEqual([engine.flows, result.restored, result.differing], [[], ["Sync a-b"], []]);
  assert.equal(byId(JSON.parse(readFileSync(join(result.saved, "flows.json"), "utf8")), "a-b-run").name, "mine");
});

test("a sync that is not expected is not installed", async (context) => {
  const { data, run } = world(context);
  assert.deepEqual((await run({ expected: [], install: handedOver("a-b") })).active, []);
  assert.equal(existsSync(join(data, "syncs", "a-b")), false);
});

test("closing the lock saves the changed flows before it restores the reviewed ones", async (context) => {
  const { engine, file, person, run } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") }, { open: true });
  person(renamed);

  const kept = await run({ expected: ["a-b"] }, { open: true });
  assert.deepEqual([kept.differing, kept.saved, byId(engine.flows, "a-b-run").name], [["Sync a-b"], null, "mine"]);

  const encrypted = readFileSync(file, "utf8");
  const closed = await run({ expected: ["a-b"] });
  assert.deepEqual([closed.restored, byId(engine.flows, "a-b-run").name], [["Sync a-b"], ""]);
  assert.equal(byId(JSON.parse(readFileSync(join(closed.saved, "flows.json"), "utf8")), "a-b-run").name, "mine");
  assert.equal(readFileSync(join(closed.saved, "flows_cred.json"), "utf8"), encrypted);
  assert.equal(statSync(join(closed.saved, "flows.json")).mode & 0o077, 0);
});

test("closing the lock brings back the settings and the password a person changed", async (context) => {
  const { engine, file, keepCredentials, run, settingsOf } = world(context);
  await run({ expected: ["a-b", "c-d"], install: handedOver("a-b") }, { open: true, mail });
  await run({ expected: ["a-b", "c-d"], install: handedOver("c-d") }, { open: true, mail });
  const elsewhere = { config: JSON.stringify({ ...settings, url: "https://elsewhere.example" }) };
  keepCredentials({ ...engine.credentials, "a-b-run": elsewhere, "mail-send": { userid: "x", password: "y" } });
  const theirs = readFileSync(file, "utf8");

  const kept = await run({ expected: ["a-b", "c-d"], install: handedOver("a-b") }, { open: true, mail });
  assert.deepEqual([kept.changed, kept.differing, settingsOf("a-b").url], [false, [PASSWORDS], "https://elsewhere.example"]);
  assert.deepEqual((await run({ expected: ["a-b", "c-d"] }, { open: true, mail })).differing, [PASSWORDS]);

  const closed = await run({ expected: ["a-b", "c-d"] }, { mail });
  assert.deepEqual([closed.changed, closed.restored], [true, [PASSWORDS]]);
  assert.deepEqual([settingsOf("a-b"), settingsOf("c-d")], [settings, settings]);
  assert.deepEqual(engine.credentials["mail-send"], { userid: "u", password: "w" });
  assert.equal(readFileSync(join(closed.saved, "flows_cred.json"), "utf8"), theirs);
  assert.deepEqual((await run({ expected: ["a-b", "c-d"] }, { mail })).restored, []);
});

test("new settings of the inventory win over those a person changed, also with the lock open", async (context) => {
  const { engine, keepCredentials, run, settingsOf } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") }, { open: true });
  keepCredentials({ ...engine.credentials, "a-b-run": { config: JSON.stringify({ ...settings, password: "theirs" }) } });
  await run({ expected: ["a-b"], install: handedOver("a-b", { settings: { ...settings, password: "new" } }) }, { open: true });
  assert.equal(settingsOf("a-b").password, "new");
});

test("a new secret of the inventory brings every sync its settings again at the deploy of its owner", async (context) => {
  const { engine, run, settingsOf } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") });
  engine.credentials = {};
  assert.equal((await run({ expected: ["a-b"], install: handedOver("a-b") }, { secret: "new" })).changed, true);
  assert.deepEqual(settingsOf("a-b"), settings);
});

test("a restore that breaks off is made again", async (context) => {
  const { data, engine, person, run } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") });
  person(renamed);
  const broken = { read: async () => ({ flows: engine.flows, rev: "0" }), write: async () => Promise.reject(new Error("gone")) };
  await assert.rejects(run({ expected: ["a-b"] }, { admin: broken }), /gone/);
  assert.deepEqual((await run({ expected: ["a-b"] })).restored, ["Sync a-b"]);
  assert.equal(readdirSync(join(data, "lock", "saved")).length, 1);
});

test("a deploy that is killed after the write does not make its own flow one of a person", async (context) => {
  const { admin, engine, run } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") }, { open: true });
  const faster = handedOver("a-b", { settings: { ...settings, interval_seconds: 60 } });
  const killed = { ...admin, write: async (...given) => admin.write(...given).then(() => Promise.reject(new Error("killed"))) };
  await assert.rejects(run({ expected: ["a-b"], install: faster }, { admin: killed, open: true }), /killed/);
  const slower = handedOver("a-b", { settings: { ...settings, interval_seconds: 900 } });
  const result = await run({ expected: ["a-b"], install: slower }, { open: true });
  assert.deepEqual([result.differing.includes("Sync a-b"), byId(engine.flows, "a-b-timer").repeat], [false, "900"]);
});

test("every sync mails over one mail node, which gets its account only when it needs one", async (context) => {
  const { engine, run } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") }, { mail });
  assert.deepEqual(byId(engine.flows, "mail-in").links, ["a-b-mail"]);
  assert.deepEqual([byId(engine.flows, "mail-send").secure, engine.credentials["mail-send"]], [true, { userid: "u", password: "w" }]);
  await run({ expected: ["a-b"] }, { mail: { ...mail, authenticated: false } });
  assert.deepEqual([byId(engine.flows, "mail-send").authtype, byId(engine.writes[1], "mail-send").credentials], ["NONE", undefined]);
});

test("rules that refuse their settings leave the running sync as it is", async (context) => {
  const { data, engine, run } = world(context);
  await run({ expected: ["a-b"], install: handedOver("a-b") });
  const files = {
    "index.js": 'module.exports = ({ PublicError }) => ({ check() {}, verify: async ({ password }) => require("./look")(PublicError, password) });',
    "look.js": "module.exports = (PublicError, password) => { throw Object.assign(new PublicError(`route ci: ${password.length} letters`), { transient: password === 'later' }); };",
  };
  const wrong = handedOver("a-b", { files });
  await assert.rejects(run({ expected: ["a-b"], install: wrong }), { message: "a-b: route ci: 6 letters", final: true });
  const later = { ...wrong, settings: { ...settings, password: "later" } };
  await assert.rejects(run({ expected: ["a-b"], install: later }), { message: "a-b: route ci: 5 letters", final: false });
  assert.equal(engine.writes.length, 1);
  assert.equal(readFileSync(join(data, "syncs", "a-b", "index.js"), "utf8"), RULES);
  assert.deepEqual(readdirSync(join(data, "lock", "verify")), []);
});

test("a setting that is missing stops the deploy, not only the sync", async (context) => {
  const { engine, run } = world(context);
  const files = { "index.js": 'module.exports = ({ PublicError }) => ({ check() { throw new PublicError("the group is missing"); } });' };
  await assert.rejects(run({ expected: ["a-b"], install: handedOver("a-b", { files }) }), { message: "a-b: the group is missing", final: true });
  assert.deepEqual(engine.writes, []);
});

test("an error of the rules themselves tells no secret", async (context) => {
  const { run } = world(context);
  const files = { "index.js": "module.exports = () => ({ check() {}, verify: ({ password }) => { throw new Error(password); } });" };
  await assert.rejects(run({ expected: ["a-b"], install: handedOver("a-b", { files }) }), (error) => {
    assert.doesNotMatch(error.message, /hidden/);
    return true;
  });
});

test("a sync reaches no file outside its folder", async (context) => {
  const { run } = world(context);
  const wrong = ["../index.js", "/etc/x.js", "a/../../b.js", "run.sh", "node_modules/../x.js"];
  for (const path of wrong) {
    await assert.rejects(run({ expected: ["a-b"], install: handedOver("a-b", { files: { "index.js": "", [path]: "" } }) }), /no file of a sync/);
  }
  await assert.rejects(run({ expected: ["a-b"], install: handedOver("a-b", { files: { "other.js": "" } }) }), /brings no index.js/);
  await assert.rejects(run({ expected: ["../x"], install: handedOver("../x") }), /no name of a sync/);
});
