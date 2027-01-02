"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { pds } = require("../../../../../../files/javascript/sync/atmo-mobilizon/pds");
const { COLLECTION, DID, OTHER, PublicError, SETTINGS, World } = require("./_world");

function connected() {
  const world = new World();
  return { world, source: pds(world.helpers, SETTINGS.pds_url) };
}

test("the repositories come from every page", async () => {
  const { world, source } = connected();
  for (const did of [DID, OTHER, "did:plc:carla"]) {
    world.pds.put("one", {}, did);
  }
  assert.deepEqual((await source.repositories()).map(({ did }) => did), [DID, OTHER, "did:plc:carla"]);
  assert.deepEqual(world.calls.map(({ path, query }) => [path, query.get("cursor")]), [
    ["/xrpc/com.atproto.sync.listRepos", null],
    ["/xrpc/com.atproto.sync.listRepos", "2"],
  ]);
});

test("the events come from the calendar of one repository, all pages of it", async () => {
  const { world, source } = connected();
  ["one", "two", "three"].forEach((key) => world.pds.put(key));
  world.pds.put("foreign", {}, OTHER);
  assert.equal((await source.records(DID)).length, 3);
  const [{ path, query }] = world.calls;
  assert.deepEqual([path, query.get("repo"), query.get("collection")], ["/xrpc/com.atproto.repo.listRecords", DID, COLLECTION]);
});

test("an answer without the list is an error, never an empty calendar", async () => {
  const { world, source } = connected();
  for (const json of [null, {}, { records: "none" }]) {
    world.pds.answer = () => ({ status: 200, json });
    await assert.rejects(source.records(DID), PublicError);
  }
});
