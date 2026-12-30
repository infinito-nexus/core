"use strict";

const assert = require("node:assert/strict");
const { mkdtempSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const { destinations, openpost, publishable } = require("../../../../../../files/javascript/sync/crossposter/openpost");
const { ACCOUNTS, PublicError, answered } = require("./_world");

const ACCESS = { url: "https://publish.example/", token: "op-token", workspace: "workspace-1" };
const COMMERCIAL = {
  name: "Commercial",
  accounts: [
    { social_account_id: "acc-x", platform: "x", default_settings: {} },
    { social_account_id: "acc-li", platform: "linkedin", default_settings: { visibility: "PUBLIC" } },
  ],
};
const desk = { accounts: ACCOUNTS, sets: [COMMERCIAL, { name: "Empty", accounts: [] }] };

/** @param {(call: object) => unknown} answer to each request, in place of OpenPost */
function client(answer) {
  const calls = [];
  const helpers = {
    PublicError,
    request: async (url, options) => {
      calls.push({ url, ...options });
      return { json: await answer({ url, ...options }, calls) };
    },
    sleep: async (seconds) => calls.push({ slept: seconds }),
    upload: async (url, options) => calls.push({ upload: url, ...options }),
  };
  return { calls, desk: openpost(ACCESS, helpers) };
}

test("a route finds its accounts by their names", () => {
  const { connected, problem } = destinations({ accounts: ["linkedin-press"] }, desk);
  assert.deepEqual([connected, problem], [[{ id: "acc-li", slug: "linkedin-press", platform: "linkedin", settings: {} }], ""]);
});

test("a missing account is named, and the connected ones stay usable", () => {
  const { connected, problem, ofSet } = destinations({ accounts: ["x-press", "myspace-press"] }, desk);
  assert.deepEqual([connected.map(({ id }) => id), problem, ofSet], [["acc-x"], "accounts myspace-press are not connected", false]);
});

test("a social set stands for its accounts with their default settings", () => {
  const { connected, problem, ofSet } = destinations({ social_set: "Commercial" }, desk);
  assert.deepEqual([connected.map(({ slug }) => slug), problem, ofSet], [["x-press", "linkedin-press"], "", true]);
  assert.deepEqual(connected[1].settings, { visibility: "PUBLIC" });
});

test("a network without text rules is named and left out", () => {
  const mixed = { name: "Mixed", accounts: [...COMMERCIAL.accounts, { social_account_id: "acc-dc", platform: "discord" }] };
  const { connected, problem } = destinations({ social_set: "Mixed" }, { ...desk, sets: [mixed] });
  assert.deepEqual([connected.map(({ platform }) => platform), problem], [["x", "linkedin"], "the crossposter has no text rules for discord"]);
});

test("an empty social set is up to its editors, a set that does not exist is a wrong route", () => {
  assert.deepEqual(destinations({ social_set: "Empty" }, desk), { connected: [], problem: "social set 'Empty' holds no connected account", ofSet: true });
  assert.deepEqual(destinations({ social_set: "Nowhere" }, desk), { connected: [], problem: "social set 'Nowhere' does not exist", ofSet: false });
});

test("the accounts and sets of the workspace are asked for with the token", async () => {
  const { calls, desk: asked } = client(({ url }) => (url.includes("accounts") ? ACCOUNTS : null));
  assert.deepEqual(await asked.desk(), { accounts: ACCOUNTS, sets: [] });
  assert.deepEqual(
    calls.map(({ url, headers }) => [url, headers.Authorization]),
    [
      ["https://publish.example/api/v1/accounts?workspace_id=workspace-1", "Bearer op-token"],
      ["https://publish.example/api/v1/social-sets?workspace_id=workspace-1", "Bearer op-token"],
    ],
  );
});

test("a publication goes out with its key, its description and its origin", async () => {
  const { calls, desk: asked } = client(() => ({ id: "pub-1" }));
  const plan = { title: "Title", text: "Body", profile: "image_post" };
  const metadata = { crossposter_source: "https://microblog.example/@press/1" };
  await asked.create({ id: "acc-x", settings: { a: 1 } }, plan, [{ media_id: "media-1", alt_text: "A red square" }], "crossposter-abc", metadata);
  const [{ method, url, headers, json }] = calls;
  assert.deepEqual([method, url, headers["Idempotency-Key"]], ["POST", "https://publish.example/api/v1/publications", "crossposter-abc"]);
  assert.deepEqual(json, {
    workspace_id: "workspace-1",
    metadata,
    title: "Title",
    content_profile: "image_post",
    source_text: "Body",
    social_account_ids: ["acc-x"],
    renditions: [{ social_account_id: "acc-x", settings: { a: 1 } }],
    media: [{ media_id: "media-1", alt_text: "A red square" }],
  });
});

test("only an upload to OpenPost itself carries the token", async (context) => {
  const folder = mkdtempSync(join(tmpdir(), "openpost-"));
  context.after(() => rmSync(folder, { recursive: true, force: true }));
  const source = join(folder, "media-0.jpg");
  writeFileSync(source, "picture");
  const places = {
    "/media/upload/media-1": ["https://publish.example/media/upload/media-1", "Bearer op-token"],
    "https://store.example/bucket/a?signature=s": ["https://store.example/bucket/a?signature=s", undefined],
  };
  for (const [place, [expected, authorization]] of Object.entries(places)) {
    const session = { complete_url: "/api/v1/media/upload-session/media-1/complete", upload: { url: place, method: "PUT", headers: { "x-amz-acl": "private" } } };
    const { calls, desk: asked } = client(({ url }) => (url.endsWith("/complete") ? { id: "media-0", deduped: true } : session));
    assert.equal(await asked.upload(source, "image/jpeg"), "media-0");
    const [opened, sent, completed] = calls;
    assert.deepEqual(opened.json, { workspace_id: "workspace-1", filename: "media-0.jpg", mime_type: "image/jpeg", size: 7 });
    assert.deepEqual([sent.upload, sent.source, sent.method], [expected, source, "PUT"]);
    assert.deepEqual([sent.headers["x-amz-acl"], sent.headers.Authorization], ["private", authorization]);
    assert.equal(completed.url, "https://publish.example/api/v1/media/upload-session/media-1/complete");
  }
});

test("publishing waits until every medium can be fetched from outside", async () => {
  const checked = { public_url_checked_at: "now", public_url_ready: true };
  const answers = [[{ public_url_checked_at: null }], [checked, { ...checked, public_url_ready: false }], [checked]];
  const { calls, desk: asked } = client(({ method }) => ({ media: method === "GET" ? answers.shift() : undefined }));
  await asked.awaitMedia("pub-1");
  assert.deepEqual(
    calls.map(({ url, slept }) => slept ?? url.replace("https://publish.example/api/v1", "")),
    ["/publications/pub-1/validate", "/publications/pub-1", 5, "/publications/pub-1/validate", "/publications/pub-1", 5, "/publications/pub-1/validate", "/publications/pub-1"],
  );
});

test("media nobody can fetch yet is asked for again later", async () => {
  const { calls, desk: asked } = client(() => ({ media: [{ public_url_checked_at: "now", public_url_ready: false }] }));
  await assert.rejects(asked.awaitMedia("pub-1"), { transient: true });
  assert.equal(calls.filter(({ slept }) => slept).length, 24);
});

test("a video waits for its analysis too, a picture does not", () => {
  const checked = { public_url_checked_at: "now", public_url_ready: true };
  const video = (analysis_status) => publishable({ ...checked, mime_type: "video/mp4", analysis_status });
  assert.deepEqual(["pending", "ready", "failed"].map(video), [false, true, true]);
  assert.equal(publishable({ ...checked, mime_type: "image/jpeg", analysis_status: "pending" }), true);
});

test("a refusal says why, and keeps what decides about the next try", async () => {
  const { desk: asked } = client(() => {
    throw answered(429, { headers: { "retry-after": "120" }, answer: `{"error":"slow down"}${" ".repeat(400)}` });
  });
  await assert.rejects(asked.publication("pub-1"), (error) => {
    assert.ok(error instanceof PublicError);
    assert.ok(error.message.startsWith('answered 429: {"error":"slow down"}'));
    assert.ok(error.message.length < 350);
    assert.deepEqual([error.status, error.transient, error.headers], [429, true, { "retry-after": "120" }]);
    return true;
  });
});
