const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const Module = require("node:module");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../../..");
process.env.PLAYWRIGHT_NETWORK_SUFFIXES = JSON.stringify({ tor: ".onion" });

const loadModule = Module._load;
Module._load = function (request, ...rest) {
  return request === "@playwright/test" ? { expect: () => ({}) } : loadModule.call(this, request, ...rest);
};
const { apiFetchOnion, apiGetOnion } = require(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/onion.js"),
);
Module._load = loadModule;

const { DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));

const URL = `https://video.${DOMAIN}/api/v1/config`;
const ONION = "http://mattermost.abcdefghijklmnop.onion/api/v4/users/me";
const CLEARNET = `https://mattermost.${DOMAIN}/api/v4/users/me`;
const OK = { status: () => 200 };

function answer(status, headers = {}) {
  return { status: () => status, headers: () => headers };
}

function scripted(...outcomes) {
  const calls = [];
  return {
    calls,
    fetch: async (url, opts) => {
      calls.push({ url, opts });
      const next = outcomes[Math.min(calls.length, outcomes.length) - 1];
      if (next instanceof Error) throw next;
      return next;
    },
  };
}

test("a rate-limited answer is fetched again once Retry-After has passed", async () => {
  const request = scripted(answer(429, { "retry-after": "0" }), answer(200));
  const response = await apiFetchOnion(request, URL, { method: "GET" });
  assert.equal(response.status(), 200);
  assert.equal(request.calls.length, 2);
  assert.deepEqual(request.calls[1], { url: URL, opts: { method: "GET" } });
});

test("a lasting rate limit hands its answer back after a bounded number of tries", async () => {
  const request = scripted(answer(429, { "retry-after": "0" }));
  const response = await apiFetchOnion(request, URL);
  assert.equal(response.status(), 429);
  assert.equal(request.calls.length, 5);
});

test("any other answer returns at once", async () => {
  const request = scripted(answer(503, { "retry-after": "0" }));
  const response = await apiFetchOnion(request, URL);
  assert.equal(response.status(), 503);
  assert.equal(request.calls.length, 1);
});

test("an onion request survives a rejected SOCKS circuit", async () => {
  const request = scripted(new Error("apiRequestContext.post: Socks5 proxy rejected connection - Failure"), OK);
  const response = await apiFetchOnion(request, ONION, { method: "POST" });
  assert.equal(response, OK);
  assert.deepEqual(
    request.calls.map((call) => call.opts.method),
    ["POST", "POST"],
  );
});

test("a clearnet request gets exactly one attempt", async () => {
  const request = scripted(new Error("socket hang up"), OK);
  await assert.rejects(apiFetchOnion(request, CLEARNET, { method: "GET" }), /socket hang up/);
  assert.equal(request.calls.length, 1);
});

test("a non-transport failure is not retried over tor either", async () => {
  const request = scripted(new Error("apiRequestContext.post: Invalid URL"), OK);
  await assert.rejects(apiFetchOnion(request, ONION, { method: "POST" }), /Invalid URL/);
  assert.equal(request.calls.length, 1);
});

test("apiGetOnion is the GET shorthand", async () => {
  const request = scripted(OK);
  await apiGetOnion(request, ONION, { headers: { a: "b" } });
  assert.deepEqual(
    request.calls.map((call) => [call.url, call.opts.method]),
    [[ONION, "GET"]],
  );
});
