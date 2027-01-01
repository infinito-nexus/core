const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const path = require("node:path");

const source = path.resolve(__dirname, "../../../../../../roles/sys-svc-compose/files/javascript/http_request.js");
const encoded = (text) => Buffer.from(text).toString("base64");

async function listening(t, answer) {
  const server = http.createServer(answer);
  await new Promise((resolve) => {
    server.listen(0, "127.0.0.1", resolve);
  });
  t.after(() => server.close());
  return `http://127.0.0.1:${server.address().port}/`;
}

function printed(t) {
  const write = process.stdout.write.bind(process.stdout);
  return new Promise((resolve) => {
    t.mock.method(process.stdout, "write", (...given) => {
      if (typeof given[0] === "string" && given[0].startsWith('{"status"')) {
        resolve(JSON.parse(given[0]));
        return true;
      }
      return write(...given);
    });
  });
}

test("the request arrives as asked and an error status is an answer", async (t) => {
  const url = await listening(t, async (request, response) => {
    const parts = await request.toArray();
    const { "x-given": given, "content-type": type } = request.headers;
    response.writeHead(409, { "Content-Type": "text/plain" });
    response.end([request.method, given, type, Buffer.concat(parts)].join(" "));
  });
  Object.assign(process.env, { HTTP_METHOD: "PUT", HTTP_URL: url });
  delete process.env.HTTP_TIMEOUT;
  Object.assign(globalThis, {
    BODY_B64: encoded('{"a": "ü"}'),
    HEADERS_B64: encoded('{"X-Given": "yes"}'),
  });
  const answer = printed(t);
  require(source);
  assert.deepEqual(await answer, {
    status: 409,
    content_type: "text/plain",
    content: 'PUT yes application/json {"a": "ü"}',
  });
});
