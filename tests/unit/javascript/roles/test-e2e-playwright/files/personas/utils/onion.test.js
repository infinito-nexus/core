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
const { apiFetchOnion } = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/onion.js"));
Module._load = loadModule;

const { DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));

const URL = `https://video.${DOMAIN}/api/v1/config`;

function answer(status, headers = {}) {
  return { status: () => status, headers: () => headers };
}

function scripted(...responses) {
  const calls = [];
  return {
    calls,
    fetch: async (url, opts) => {
      calls.push({ url, opts });
      return responses[Math.min(calls.length, responses.length) - 1];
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
