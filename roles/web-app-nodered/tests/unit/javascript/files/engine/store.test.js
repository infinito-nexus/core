"use strict";

const assert = require("node:assert/strict");
const { join } = require("node:path");
const test = require("node:test");

const { Store } = require("../../../../../files/javascript/engine/store");

const directory = join(__dirname, "../../../../../files/sql");

function pool({ held = true, giveFails = false, query = async () => ({ rows: [] }) } = {}) {
  const released = [];
  const client = {
    query: async (text) => {
      if (/pg_try_advisory_lock/.test(text)) {
        return { rows: [{ held }] };
      }
      if (giveFails) {
        throw new Error("connection lost");
      }
      return { rows: [] };
    },
    release: (error) => released.push(error),
  };
  return { connect: async () => client, query, released };
}

test("work another process holds is not started", async () => {
  const taken = pool({ held: false });
  const store = new Store({ pool: pool(), locks: taken, directory });
  assert.deepEqual(await store.exclusive("a-b", () => assert.fail("two processes ran one sync")), { held: false });
  assert.deepEqual(taken.released, [undefined]);
});

test("a connection that could not give its lock back is closed, not used again", async () => {
  const lost = pool({ giveFails: true });
  const { result } = await new Store({ pool: pool(), locks: lost, directory }).exclusive("a-b", async () => "done");
  assert.equal(result, "done");
  assert.match(lost.released[0].message, /connection lost/);
});

test("the lock is given back when the work fails", async () => {
  const good = pool();
  const store = new Store({ pool: pool(), locks: good, directory });
  await assert.rejects(store.exclusive("a-b", async () => Promise.reject(new Error("broken"))), /broken/);
  assert.deepEqual(good.released, [undefined]);
});

test("a mail marks the failures it named by key and revision", async () => {
  const asked = [];
  const store = new Store({ pool: pool({ query: async (text, values) => asked.push({ values }) && { rows: [] } }), directory });
  await store.markMailed("a-b", [
    { key: "x", revision: "1", error: "refused" },
    { key: "y", revision: "2", error: "refused" },
  ]);
  assert.deepEqual(asked.at(-1).values, ["a-b", ["x", "y"], ["1", "2"]]);
});

const memory = {
  pairs: [{ kind: "event", left: "at://a", right: 7, known: { cid: "c1" } }],
  values: [{ name: "rev did:a", value: "r1" }],
};

test("what an older program knew goes to the database in one statement, so a broken one keeps nothing", async () => {
  const written = [];
  const failing = { broken: true };
  const store = new Store({
    pool: pool({
      query: async (text, values) => {
        if (values) {
          written.push(values);
          if (failing.broken) {
            throw new Error("connection lost");
          }
          return { rows: [{ sync: "a-b" }] };
        }
        return { rows: [] };
      },
    }),
    directory,
  });
  await assert.rejects(store.takeOver("a-b", memory), /connection lost/);
  assert.equal(written.length, 1);
  failing.broken = false;
  assert.equal(await store.takeOver("a-b", memory), true);
  const [sync, pairs, values] = written.at(-1);
  assert.equal(sync, "a-b");
  assert.deepEqual(JSON.parse(pairs), [{ kind: "event", left_id: "at://a", right_id: 7, known: { cid: "c1" } }]);
  assert.deepEqual(JSON.parse(values), memory.values);
});

test("a pair that lacks an id reaches the database without one, for its columns to refuse", async () => {
  const written = [];
  const store = new Store({ pool: pool({ query: async (text, values) => ({ rows: values ? (written.push(values), []) : [] }) }), directory });
  const [{ kind, left, known }] = memory.pairs;
  await store.takeOver("a-b", { pairs: [{ kind, left, right: null, known }, { kind, left, known }], values: [] });
  assert.deepEqual(JSON.parse(written[0][1]).map(({ right_id: right }) => right), [null, undefined]);
});

test("a second takeover says that nothing was kept", async () => {
  assert.equal(await new Store({ pool: pool(), directory }).takeOver("a-b", memory), false);
});

test("the tables are made again after a database that was not there yet", async () => {
  let there = false;
  const statements = [];
  const store = new Store({
    pool: pool({
      query: async (text) => {
        if (!there) {
          throw new Error("refused");
        }
        statements.push(text);
        return { rows: [] };
      },
    }),
    directory,
  });
  await assert.rejects(store.items("a-b"), /refused/);
  there = true;
  await store.items("a-b");
  const made = statements.length;
  await store.items("a-b");
  assert.equal(statements.length, made + 1);
});
