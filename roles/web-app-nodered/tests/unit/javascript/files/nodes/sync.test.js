"use strict";

const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const { mkdirSync, mkdtempSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const register = require("../../../../../files/javascript/nodes/sync");

const ENTRY = { finishedAt: new Date(0), errors: 0, changes: 1, unmailed: [], recipients: ["author"] };

function world(context, engine = {}, changes = {}) {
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
        held: false,
        ...changes,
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
  const failed = { key: "x", revision: "1", tries: 3, error: "refused" };
  const entries = [ENTRY, { ...ENTRY, errors: 1, unmailed: [failed] }];
  const { node } = world(context, { run: async () => entries.shift() });
  const run = node("sync run", { sync: "a-b" }, {});

  const [entry, nothing] = (await run.receive({})).sent;
  assert.deepEqual([Object.keys(entry.payload), nothing], [["finishedAt", "errors", "changes"], null]);
  const [, mail] = (await run.receive({})).sent;
  assert.deepEqual([mail.to, mail.infinito], ["t, author", { sync: "a-b", items: [{ key: "x", revision: "1" }] }]);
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

const X = { key: "x", revision: "1" };
const Y = { key: "y", revision: "1" };

test("an item counts as mailed once the mail is out", async (context) => {
  const { node, seen } = world(context);
  await node("sync mailed", {}).receive({ infinito: { sync: "a-b", items: [X] } });
  assert.deepEqual(seen.mailed, [["a-b", [X]]]);
});

/** @returns {object} the node a mail comes back to, `mail`, which starts a run and gives its mail, and what was seen */
function mailing(context, unmailed) {
  const failed = (item) => ({ ...item, tries: 3, error: "refused" });
  const { node, seen } = world(context, { run: async () => ({ ...ENTRY, unmailed: unmailed().map(failed) }) });
  const run = node("sync run", { sync: "a-b" }, {});
  return { mail: async () => (await run.receive({})).sent[1], mailed: node("sync mailed", {}), seen };
}

test("a mail on its way is not sent again, and one that did not leave is", async (context) => {
  const unmailed = [X];
  const { mail, mailed, seen } = mailing(context, () => unmailed);

  const first = await mail();
  assert.deepEqual(first.infinito.items, [X]);
  assert.equal(await mail(), null);
  unmailed.push(Y);
  assert.deepEqual((await mail()).infinito.items, [Y]);

  const { error } = await mailed.receive({ ...first, error: { message: "the server is busy" } });
  assert.match(error, /^a-b: the mail did not leave: the server is busy/);
  assert.deepEqual([seen.mailed, (await mail()).infinito.items], [[], [X]]);

  mailed.emit("close");
  assert.deepEqual((await mail()).infinito.items, [X, Y]);
});

test("a newer failure of an item gets a mail of its own while the former one is on its way", async (context) => {
  const newer = { key: "x", revision: "2" };
  const failures = [X, newer, newer, newer];
  const { mail, mailed, seen } = mailing(context, () => [failures.shift()]);

  const first = await mail();
  const second = await mail();
  assert.deepEqual([first, second].map((sent) => sent?.infinito.items), [[X], [newer]]);
  await mailed.receive(first);
  assert.deepEqual([seen.mailed, await mail()], [[["a-b", [X]]], null]);
  await mailed.receive({ ...second, error: { message: "the server is busy" } });
  assert.deepEqual((await mail()).infinito.items, [newer]);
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
  assert.deepEqual(await get("/runs.json"), { code: 200, body: { editor: null, held: false, person: "anna", syncs: [{ id: "a-b" }] } });
});

test("the page hears that the lock holds the flows back, until a deploy starts them", async (context) => {
  const active = [];
  const { get } = world(context, { overview: async () => [...active] }, { held: true });
  assert.equal((await get("/runs.json")).body.held, true);
  active.push({ id: "a-b" });
  assert.equal((await get("/runs.json")).body.held, false);
});
