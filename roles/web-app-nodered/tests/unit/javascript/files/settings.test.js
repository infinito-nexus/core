"use strict";

const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const Module = require("node:module");
const { join } = require("node:path");
const test = require("node:test");

const { variables } = require("./_variables");

const FILE = require.resolve("../../../../files/javascript/settings");
const SQL = join(__dirname, "../../../../files/sql");
const load = Module._load;

class Pool extends EventEmitter {
  #free;
  #waiting = [];

  constructor({ max }) {
    super();
    this.#free = max;
  }

  async connect() {
    if (this.#free === 0) {
      await new Promise((resolve) => this.#waiting.push(resolve));
    } else {
      this.#free -= 1;
    }
    const client = Object.assign(new EventEmitter(), { query: async () => ({ rows: [{ held: true }] }), release: () => this.#release() });
    this.emit("connect", client);
    return client;
  }

  #release() {
    const next = this.#waiting.shift();
    if (next) {
      next();
    } else {
      this.#free += 1;
    }
  }

  async query(...given) {
    const client = await this.connect();
    try {
      return await client.query(...given);
    } finally {
      client.release();
    }
  }
}

function started(context, changes, start) {
  const before = { ...process.env };
  const stands = { pg: { Pool }, "./lock/start": start };
  Module._load = (name, ...rest) => stands[name] ?? load(name, ...rest);
  context.after(() => {
    Module._load = load;
    Object.assign(process.env, before);
    delete require.cache[FILE];
  });
  Object.assign(process.env, variables(changes));
  delete require.cache[FILE];
  return require(FILE);
}

function settings(context, changes, tidied = []) {
  return started(context, changes, { reviewed: () => true, tidy: (data, { open }) => tidied.push([data, open]) && null });
}

test("the closed lock turns the editor off, and the page of the runs offers none", (context) => {
  const closed = settings(context, { NODERED_LOCK_OPEN: "false" });
  assert.deepEqual([closed.disableEditor, closed.infinito.editor], [true, null]);
  const open = settings(context, { NODERED_LOCK_OPEN: "true" });
  assert.deepEqual([open.disableEditor, open.infinito.editor], [false, "/editor/"]);
});

test("the data folder is tidied before Node-RED reads it, as the lock asks", (context) => {
  const tidied = [];
  const { userDir } = settings(context, { NODERED_LOCK_OPEN: "false" }, tidied);
  settings(context, { NODERED_LOCK_OPEN: "true" }, tidied);
  assert.deepEqual(tidied, [[userDir, false], [userDir, true]]);
});

test("with the lock closed only the flows of the last deploy start, with it open every flow does", (context) => {
  const starts = (open, reviewed) => {
    const asked = [];
    const start = { reviewed: (data) => asked.push(data) && reviewed, tidy: () => null };
    const { infinito, safeMode, userDir } = started(context, { NODERED_LOCK_OPEN: String(open) }, start);
    assert.ok(asked.every((data) => data === userDir));
    assert.equal(infinito.held, safeMode);
    return !safeMode;
  };
  assert.deepEqual([starts(false, true), starts(false, false)], [true, false]);
  assert.deepEqual([starts(true, true), starts(true, false)], [true, true]);
});

test("however many syncs start at once, the lock of one never waits for the work of another", async (context) => {
  const { store } = settings(context).infinito;
  store.directory = SQL;
  const syncs = Array.from({ length: 50 }, (none, index) => `sync-${index}`);
  const results = await Promise.all(syncs.map((id) => store.exclusive(id, async () => (await store.items(id)).length)));
  assert.equal(results.filter(({ held, result }) => held && result === 1).length, syncs.length);
});

test("a database that drops the connection of a lock ends neither the run nor Node-RED", async (context) => {
  const { store } = settings(context).infinito;
  store.directory = SQL;
  let holder;
  store.locks.on("connect", (client) => {
    holder = client;
  });
  const outcome = await store.exclusive("a-b", async () => {
    holder.emit("error", new Error("Connection terminated unexpectedly"));
    return "done";
  });
  assert.deepEqual(outcome, { held: true, result: "done" });
});

test("the secrets leave the environment once they are read", (context) => {
  settings(context);
  assert.deepEqual(Object.keys(process.env).filter((name) => name.startsWith("NODERED_")), []);
});

test("the nodes know where a mail goes, not how the mail server is reached", (context) => {
  const mail = {
    NODERED_MAIL_ENABLED: "true",
    NODERED_MAIL_HOST: "mail",
    NODERED_MAIL_PORT: "465",
    NODERED_MAIL_SECURE: "true",
    NODERED_MAIL_AUTH: "true",
    NODERED_MAIL_USERNAME: "u",
    NODERED_MAIL_PASSWORD: "w",
    NODERED_MAIL_FROM: "from@example.org",
    NODERED_MAIL_TO: "to@example.org",
  };
  assert.deepEqual(settings(context, mail).infinito.mail, { from: "from@example.org", to: "to@example.org" });
});
