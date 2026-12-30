"use strict";

const assert = require("node:assert/strict");
const { createHmac } = require("node:crypto");
const test = require("node:test");

const { PublicError, request, signed } = require("../../../../../files/javascript/engine/http");

const URL_WITH_SECRET = "https://app.example/api/items?token=hidden";
const answering = (status, body, headers = {}) => async () => new Response(body, { status, headers });

test("an answer comes back as JSON", async () => {
  const { json } = await request(URL_WITH_SECRET, { fetch: answering(200, '{"id":1}', { "content-type": "application/json" }) });
  assert.deepEqual(json, { id: 1 });
});

test("a body is sent as JSON with its type", async () => {
  let sent;
  await request(URL_WITH_SECRET, {
    method: "POST",
    json: { a: 1 },
    fetch: async (url, options) => {
      sent = options;
      return new Response(null, { status: 204 });
    },
  });
  assert.equal(sent.body, '{"a":1}');
  assert.equal(sent.headers["Content-Type"], "application/json");
});

test("a refusal names the place and the status, neither the query nor the answer", async () => {
  const call = request(URL_WITH_SECRET, { fetch: answering(422, "Dear diary", { "retry-after": "5" }) });
  await assert.rejects(call, (error) => {
    assert.ok(error instanceof PublicError);
    assert.equal(error.message, "GET https://app.example/api/items answered 422");
    assert.equal(error.transient, false);
    assert.equal(error.headers["retry-after"], "5");
    assert.equal(error.answer, "Dear diary");
    return true;
  });
});

test("no answer can be tried again", async () => {
  const lost = Object.assign(new TypeError("fetch failed to https://app.example/?token=hidden"), { cause: { code: "ECONNREFUSED" } });
  const call = request(URL_WITH_SECRET, {
    fetch: async () => {
      throw lost;
    },
  });
  await assert.rejects(call, (error) => {
    assert.equal(error.message, "GET https://app.example/api/items gave no answer (ECONNREFUSED)");
    assert.equal(error.transient, true);
    return true;
  });
});

test("a rule sets how long the other side may take", async () => {
  const never = (url, { signal }) => new Promise((resolve, reject) => signal.addEventListener("abort", () => reject(signal.reason)));
  const waiting = setTimeout(() => {}, 10_000);
  await assert.rejects(request(URL_WITH_SECRET, { timeoutSeconds: 0.01, fetch: never }), {
    message: "GET https://app.example/api/items gave no answer (TimeoutError)",
    transient: true,
    refused: false,
  });
  clearTimeout(waiting);
});

test("a credential in the path stays out of the error", async () => {
  const call = request("https://app.example/bot123:hidden/send?x=1", { method: "POST", secretPath: true, fetch: answering(404, "") });
  await assert.rejects(call, { message: "POST https://app.example answered 404" });
});

test("an error tells whether the request can have changed anything", async () => {
  const failing = (code) => async () => {
    throw Object.assign(new TypeError("fetch failed"), { cause: { code } });
  };
  const cases = [
    [answering(429, ""), true],
    [answering(502, ""), false],
    [failing("ENOTFOUND"), true],
    [failing("UND_ERR_SOCKET"), false],
  ];
  for (const [send, refused] of cases) {
    await assert.rejects(request(URL_WITH_SECRET, { fetch: send }), { refused });
  }
});

function redirecting(calls, times) {
  return async (url, { headers, redirect }) => {
    calls.push({ url, headers, redirect });
    return calls.length <= times ? new Response(null, { status: 302, headers: { location: "https://store.example/file?signature=x" } }) : new Response("bytes");
  };
}

test("a redirect is followed only when it is asked for, once, and without the credentials", async () => {
  const calls = [];
  const headers = { Authorization: "Bearer secret" };
  const { text } = await request(URL_WITH_SECRET, { headers, forward: true, fetch: redirecting(calls, 1) });
  assert.equal(text, "bytes");
  assert.deepEqual(calls.map(({ url, redirect }) => [url, redirect]), [
    [URL_WITH_SECRET, "manual"],
    ["https://store.example/file?signature=x", "error"],
  ]);
  assert.equal(calls[0].headers.Authorization, "Bearer secret");
  assert.equal("Authorization" in calls[1].headers, false);
  await assert.rejects(request(URL_WITH_SECRET, { headers, fetch: redirecting([], 1) }), { status: 302 });
  await assert.rejects(request(URL_WITH_SECRET, { headers, forward: true, fetch: redirecting([], 2) }), { status: 302 });
});

test("a secret path stays out of the error also where a redirect leads to", async () => {
  const send = async (url) =>
    url.startsWith("https://store.example")
      ? new Response("", { status: 403 })
      : new Response(null, { status: 302, headers: { location: "https://store.example/file/Letter%20to%20Dora.pdf" } });
  const call = request("https://app.example/download/Letter%20to%20Dora.pdf", { forward: true, secretPath: true, fetch: send });
  await assert.rejects(call, { message: "GET https://store.example answered 403" });
});

test("only the right signature over the unchanged body counts", () => {
  const body = Buffer.from('{"id": 1}');
  const signature = createHmac("sha1", "key").update(body).digest("hex");
  const check = (changes) => signed({ algorithm: "sha1", secret: "key", body, signature, ...changes });
  assert.equal(check({}), true);
  assert.equal(check({ body: Buffer.from('{"id":1}') }), false);
  assert.equal(check({ signature: `${signature.slice(0, -1)}x` }), false);
  assert.equal(check({ signature: "" }), false);
  assert.equal(check({ signature: undefined }), false);
  assert.equal(check({ secret: "" }), false);
});
