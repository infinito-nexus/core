"use strict";

const assert = require("node:assert/strict");
const { join } = require("node:path");
const { test } = require("node:test");

const { SYNC, world } = require("./_world");
const { forms } = require(join(SYNC, "forms"));

test("answers of many pages come back complete and the oldest first", async () => {
  const engine = world("zammad");
  const form = engine.cloud.form();
  Array.from({ length: 47 }, () => engine.later(() => engine.cloud.submit(form, {})));
  const source = forms(engine.helpers, engine.settings.nextcloud);

  const all = await source.answers(form.id, 0);
  assert.deepEqual(all.map(({ id }) => id), form.submissions.map(({ id }) => id));

  const { timestamp } = form.submissions[40];
  assert.deepEqual((await source.answers(form.id, timestamp)).map(({ id }) => id), [41, 42, 43, 44, 45, 46, 47]);
});

test("the form of the last run is asked for first, else the oldest one of its owner counts", async () => {
  const engine = world("zammad");
  const [first, second] = [engine.cloud.form(), engine.cloud.form()];
  const source = forms(engine.helpers, engine.settings.nextcloud);
  const wanted = { owner: "anna", title: " Ask  us" };
  const offered = await source.shared();
  assert.equal((await source.pick(offered, wanted)).id, first.id);
  assert.equal((await source.pick(offered, wanted, second.hash)).id, second.id);
  assert.equal(await source.pick(offered, { ...wanted, owner: "bert" }), undefined);
});
