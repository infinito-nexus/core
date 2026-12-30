"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { deployHeader } = require("../../../../../files/javascript/identity");
const { Admin } = require("../../../../../files/javascript/lock/admin");

test("the deploy signs itself in, and writes on the revision it read", async () => {
  const calls = [];
  const request = async (url, options) => {
    calls.push({ url, ...options });
    return { json: { flows: [{ id: "a" }], rev: "7" } };
  };
  const admin = new Admin({ url: "http://127.0.0.1:1880/editor", secret: "platform-secret", request });
  const { flows, rev } = await admin.read();
  await admin.write(flows, rev);

  const [read, write] = calls;
  const expected = { "Node-RED-API-Version": "v2", ...deployHeader("platform-secret") };
  assert.deepEqual([read.url, read.method, read.headers], ["http://127.0.0.1:1880/editor/flows", undefined, expected]);
  assert.deepEqual([write.url, write.method], [read.url, "POST"]);
  assert.deepEqual(write.headers, { ...expected, "Node-RED-Deployment-Type": "full" });
  assert.deepEqual(write.json, { flows: [{ id: "a" }], rev: "7" });
  assert.equal(JSON.stringify(calls).includes("platform-secret"), false);
});
