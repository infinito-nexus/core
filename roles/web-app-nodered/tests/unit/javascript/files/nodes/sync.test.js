"use strict";

const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const { mkdirSync, mkdtempSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const register = require("../../../../../files/javascript/nodes/sync");

const ENTRY = { finishedAt: new Date(0), errors: 0, changes: 1, unmailed: [], recipients: ["author"] };

function world(context, engine = {}) {
  const syncs = mkdtempSync(join(tmpdir(), "nodered-"));
  context.after(() => rmSync(syncs, { recursive: true, force: true }));
  mkdirSync(join(syncs, "a-b"));
  writeFileSync(join(syncs, "a-b", "index.js"), "module.exports = () => ({ check() {}, read() {}, plan() {}, apply() {} });");

  const types = {};
  const routes = {};
  const seen = { activated: [], mailed: [] };
  const RED = {
    settings: {
      infinito: {
        engine: { active: ["a-b"], activate: (id, rules, settings) => seen.activated.push([id, settings]), ...engine },
        store: { markMailed: async (...given) => seen.mailed.push(given) },
        syncs,
        mail: { from: "f", to: "t" },
        editor: null,
      },
    },
    nodes: {
      createNode: () => {},
      registerType: (name, constructor) => {
        types[name] = constructor;
      },
    },
    httpNode: {
      get: (path, handler) => {
        routes[path] = handler;
      },
    },
  };
  register(RED);

  const node = (type, options, credentials) => {
    const made = Object.assign(new EventEmitter(), { credentials, shown: [], faults: [] });
    made.status = (status) => made.shown.push(status);
    made.error = made.warn = (text) => made.faults.push(text);
    types[type].call(made, options);
    made.receive = (msg) =>
      new Promise((resolve) => {
        const sent = [];
        made.emit("input", msg, (messages) => sent.push(messages), (error) => resolve({ sent: sent[0], error }));
      });
    return made;
  };
  const get = (path) =>
    new Promise((resolve) => {
      const response = { code: 200, status: (code) => Object.assign(response, { code }), json: (body) => resolve({ code: response.code, body }) };
      routes[path]({ person: { username: "anna" } }, response);
    });
  return { get, node, seen };
}

test("a sync starts with the settings the deploy handed over as a credential", (context) => {
  const { node, seen } = world(context);
  const run = node("sync run", { sync: "a-b" }, { config: '{"dry_run":true}' });
  assert.deepEqual(seen.activated, [["a-b", { dry_run: true }]]);
  assert.equal(run.shown.at(-1).text, "active");
});

test("a sync without its rules says so and never runs", (context) => {
  const { node, seen } = world(context);
  const run = node("sync run", { sync: "c-d" }, {});
  assert.deepEqual([run.shown.at(-1).fill, run.listenerCount("input"), seen.activated], ["red", 0, []]);
  assert.match(run.faults[0], /^c-d: /);
});

test("a run sends its entry, and a mail only for items that failed for good", async (context) => {
  const failed = { key: "x", tries: 3, error: "refused" };
  const entries = [ENTRY, { ...ENTRY, errors: 1, unmailed: [failed] }];
  const { node } = world(context, { run: async () => entries.shift() });
  const run = node("sync run", { sync: "a-b" }, {});

  const [entry, nothing] = (await run.receive({})).sent;
  assert.deepEqual([Object.keys(entry.payload), nothing], [["finishedAt", "errors", "changes"], null]);
  const [, mail] = (await run.receive({})).sent;
  assert.deepEqual([mail.to, mail.infinito], ["t, author", { sync: "a-b", keys: ["x"] }]);
});

test("a run that another one holds back sends nothing", async (context) => {
  const { node } = world(context, { run: async () => null });
  const { sent, error } = await node("sync run", { sync: "a-b" }, {}).receive({});
  assert.deepEqual([sent, error], [undefined, undefined]);
});

test("a run that breaks off is a fault of its node", async (context) => {
  const { node } = world(context, { run: async () => Promise.reject(new Error("secret text")) });
  const { error } = await node("sync run", { sync: "a-b" }, {}).receive({});
  assert.match(error, /^a-b: /);
  assert.doesNotMatch(error, /secret text/);
});

test("only a signed notice starts a run", async (context) => {
  const accepts = (id, { headers }) => {
    if (headers.broken) {
      throw new Error("broken");
    }
    return headers.signature === "good";
  };
  const { node } = world(context, { accepts, answers: () => false });
  const notice = node("sync notice", { sync: "a-b" });
  const send = async (headers) => (await notice.receive({ req: { headers }, payload: {} })).sent;

  const [good, start] = await send({ signature: "good" });
  assert.deepEqual([good.statusCode, start], [202, { cause: "notice" }]);
  const [forged, none] = await send({ signature: "bad" });
  assert.deepEqual([forged.statusCode, none], [403, null]);
  const [broken, still] = await send({ broken: true });
  assert.deepEqual([broken.statusCode, still], [403, null]);
});

test("a sender that waits gets the answer of the rules, or hears that there is none", async (context) => {
  const answers = [async () => ({ passed: true }), async () => Promise.reject(new Error("secret text"))];
  const { node } = world(context, { accepts: () => true, answers: () => true, answer: () => answers.shift()() });
  const notice = node("sync notice", { sync: "a-b" });
  const send = async () => (await notice.receive({ req: { headers: {} }, payload: {} })).sent;

  const [good, start] = await send();
  assert.deepEqual([good.statusCode, good.payload, start], [200, { passed: true }, null]);
  const [broken] = await send();
  assert.deepEqual([broken.statusCode, broken.payload], [503, ""]);
  assert.doesNotMatch(notice.faults[0], /secret text/);
});

test("an item counts as mailed once the mail is out", async (context) => {
  const { node, seen } = world(context);
  await node("sync mailed", {}).receive({ infinito: { sync: "a-b", keys: ["x"] } });
  assert.deepEqual(seen.mailed, [["a-b", ["x"]]]);
});

test("a mail on its way is not sent again, and one that did not leave is", async (context) => {
  const unmailed = [{ key: "x", tries: 3, error: "refused" }];
  const { node, seen } = world(context, { run: async () => ({ ...ENTRY, unmailed }) });
  const run = node("sync run", { sync: "a-b" }, {});
  const mailed = node("sync mailed", {});
  const mail = async () => (await run.receive({})).sent[1];

  const first = await mail();
  assert.deepEqual(first.infinito.keys, ["x"]);
  assert.equal(await mail(), null);
  unmailed.push({ key: "y", tries: 3, error: "refused" });
  assert.deepEqual((await mail()).infinito.keys, ["y"]);

  const { error } = await mailed.receive({ ...first, error: { message: "the server is busy" } });
  assert.match(error, /^a-b: the mail did not leave: the server is busy/);
  assert.deepEqual([seen.mailed, (await mail()).infinito.keys], [[], ["x"]]);

  mailed.emit("close");
  assert.deepEqual((await mail()).infinito.keys, ["x", "y"]);
});

test("a late sync and a lost database make the app unhealthy", async (context) => {
  let answer = async () => [];
  const { get } = world(context, { stale: () => answer() });
  assert.deepEqual(await get("/health"), { code: 200, body: { late: [] } });
  answer = async () => ["a-b"];
  assert.deepEqual(await get("/health"), { code: 503, body: { late: ["a-b"] } });
  answer = async () => Promise.reject(new Error("gone"));
  assert.deepEqual(await get("/health"), { code: 503, body: { late: ["a-b"] } });
});

test("the entries of the runs name the person who asks", async (context) => {
  const { get } = world(context, { overview: async () => [{ id: "a-b" }] });
  assert.deepEqual(await get("/runs.json"), { code: 200, body: { editor: null, person: "anna", syncs: [{ id: "a-b" }] } });
});
