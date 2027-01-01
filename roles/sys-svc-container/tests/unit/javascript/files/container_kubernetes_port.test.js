const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createServer } = require("node:http");
const { join } = require("node:path");
const { PassThrough } = require("node:stream");
const { compileFunction } = require("node:vm");

const PROGRAM = compileFunction(
  readFileSync(
    join(__dirname, "../../../../../../roles/sys-svc-container/files/javascript/container_kubernetes_port.js"),
    "utf8",
  ),
  ["require", "process", "console"],
);
const REQUEST = "POST /login HTTP/1.1\r\nHost: a\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok";
const MOMENT = 200;

function listen(t, answer) {
  const server = createServer(answer);
  t.after(() => server.close());
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server.address().port)));
}

async function run(port) {
  const got = { stdout: "", stderr: "" };
  const own = { argv: [process.execPath, String(port)], stdin: new PassThrough(), stdout: new PassThrough(), exitCode: 0 };
  own.stdout.on("data", (part) => { got.stdout += part; });
  own.stdin.end(REQUEST);
  await new Promise((resolve) => {
    own.stdout.on("end", resolve);
    PROGRAM(require, own, { error: (text) => { got.stderr += text; setImmediate(resolve); } });
  });
  return { ...got, status: own.exitCode };
}

test("a server that needs a moment still answers after the input has ended", async (t) => {
  const port = await listen(t, (request, response) => {
    request.resume();
    setTimeout(() => response.end(`${request.method} ${request.url}`), MOMENT);
  });
  const { stdout, status } = await run(port);
  assert.match(stdout, /^HTTP\/1\.1 200 OK\r\n/);
  assert.match(stdout, /POST \/login$/);
  assert.equal(status, 0);
});

test("a port nobody listens on fails without an answer", async () => {
  const server = createServer();
  const port = await new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server.address().port)));
  await new Promise((resolve) => server.close(resolve));
  const { stdout, stderr, status } = await run(port);
  assert.equal(stdout, "");
  assert.match(stderr, /ECONNREFUSED/);
  assert.equal(status, 1);
});
