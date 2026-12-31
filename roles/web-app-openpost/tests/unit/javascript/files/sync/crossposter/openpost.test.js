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

const SOURCE = "https://microblog.example/@press/1";
const of = (id, changes = {}) => ({ id, status: "draft", metadata: { crossposter_source: SOURCE }, renditions: [{ social_account_id: "acc-x" }], ...changes });

/** @returns {Promise<object>} what a creation gives whose key OpenPost knows with another content, while it holds these publications */
function repeated(held) {
  const { desk: asked } = client(({ method, url }) => {
    if (method === "POST") {
      throw answered(409);
    }
    const query = new URL(url).searchParams;
    return held.slice(Number(query.get("offset")), Number(query.get("offset")) + Number(query.get("limit")));
  });
  return asked.create({ id: "acc-x", settings: {} }, { title: "", text: "", profile: "" }, [], "crossposter-abc", { crossposter_source: SOURCE });
}

test("a repeated creation finds what the first one left, however many publications came after it", async () => {
  const others = [
    of("other-post", { metadata: { crossposter_source: "https://microblog.example/@press/2" } }),
    of("other-account", { renditions: [{ social_account_id: "acc-li" }] }),
    of("failed", { status: "failed" }),
    of("by-hand", { metadata: null, renditions: null }),
  ];
  assert.equal((await repeated([...others, of("mine"), of("older")])).id, "mine");
  const many = Array.from({ length: 450 }, (_, number) => of(`other-${number}`, { metadata: {} }));
  assert.equal((await repeated([...many, of("mine")])).id, "mine");
  await assert.rejects(repeated([...many.slice(0, 400), ...others]), { status: 409, transient: true });
});

test("a draft takes another content only as the one it was read as", async () => {
  const { calls, desk: asked } = client(() => ({ id: "pub-1", revision: 4 }));
  const media = [{ media_id: "media-1", alt_text: "A red square" }];
  await asked.rewrite({ id: "pub-1", revision: 3 }, { id: "acc-x", settings: { a: 1 } }, { title: "Title", text: "Body", profile: "image_post" }, media, { crossposter_source: SOURCE });
  const [{ method, url, json }] = calls;
  assert.deepEqual([method, url], ["PUT", "https://publish.example/api/v1/publications/pub-1"]);
  assert.deepEqual(json, {
    expected_revision: 3,
    metadata: { crossposter_source: SOURCE },
    title: "Title",
    content_profile: "image_post",
    source_text: "Body",
    segments: [{ title: "Title", body: "Body", media }],
    renditions: [{ social_account_id: "acc-x", settings: { a: 1 } }],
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
