"use strict";

const assert = require("node:assert/strict");
const { once } = require("node:events");
const { mkdtempSync, rmSync } = require("node:fs");
const { createServer } = require("node:http");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const { main } = require("../../../../files/javascript/deploy");
const { variables } = require("./_variables");

const ORDER = JSON.stringify({ expected: [], install: null });
const RULES = "module.exports = () => ({ check() {} });";
const memory = { pairs: [{ kind: "event", left: "a", right: "1", known: {} }], values: [] };
const handedOver = (expected, rules = RULES) => JSON.stringify({ expected, install: { id: "a-b", files: { "index.js": rules }, settings: {}, memory } });

async function refusing(context) {
  const calls = [];
  const server = createServer((request, response) => {
    calls.push(request.url);
    response.writeHead(401).end("Unauthorized");
  });
  server.listen(0, "127.0.0.1");
  const data = mkdtempSync(join(tmpdir(), "nodered-"));
  context.after(() => {
    server.close();
    rmSync(data, { recursive: true, force: true });
  });
  await once(server, "listening");
  const env = variables({ NODERED_PORT: String(server.address().port), NODERED_PROXY_SECRET: "platform-secret" });
  const connect = async (database, work) => {
    assert.equal(database.host, env.NODERED_DATABASE_HOST);
    return work({ takeOver: async (id, kept) => calls.push([id, kept]) });
  };
  return { calls, env, surroundings: { connect, data } };
}

test("a deploy without its variables fails and names the first one", async () => {
  await assert.rejects(main({}, ORDER), { message: "NODERED_PORT is not set" });
});

test("a refused deploy fails without showing its secrets", async (context) => {
  const { calls, env, surroundings } = await refusing(context);
  await assert.rejects(main(env, ORDER, surroundings), (error) => {
    assert.match(error.message, /401/);
    assert.doesNotMatch(error.message, /platform-secret/);
    return true;
  });
  assert.deepEqual(calls, ["/editor/flows"]);
});

test("what an older program knew is kept before Node-RED hears of the sync", async (context) => {
  const { calls, env, surroundings } = await refusing(context);
  await assert.rejects(main(env, handedOver(["a-b"]), surroundings), /401/);
  assert.deepEqual(calls, [["a-b", memory], "/editor/flows"]);
});

test("a sync whose takeover fails is not installed", async (context) => {
  const { calls, env, surroundings } = await refusing(context);
  const connect = async () => Promise.reject(new Error("no database"));
  await assert.rejects(main(env, handedOver(["a-b"]), { ...surroundings, connect }), /no database/);
  assert.deepEqual(calls, []);
});

test("neither Node-RED nor the database hears of a sync that refuses its settings", async (context) => {
  const { calls, env, surroundings } = await refusing(context);
  const rules = 'module.exports = ({ PublicError }) => ({ check() {}, verify() { throw new PublicError("no route"); } });';
  await assert.rejects(main(env, handedOver(["a-b"], rules), surroundings), { message: "a-b: no route", final: true });
  assert.deepEqual(calls, []);
});

test("nothing is taken over for a sync that is not expected", async (context) => {
  const { calls, env, surroundings } = await refusing(context);
  const connect = () => assert.fail("the state of a sync that is off was touched");
  await assert.rejects(main(env, handedOver([]), { ...surroundings, connect }), /401/);
  assert.deepEqual(calls, ["/editor/flows"]);
});
