"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { setImmediate } = require("node:timers/promises");

const PAGE = require.resolve("../../../../../files/javascript/page/runs");
const AT = "2026-01-02T03:04:05.000Z";

class Part {
  constructor(name = "") {
    this.name = name;
    this.parts = new Map();
    this.children = [];
    this.dataset = {};
  }

  get content() {
    return this;
  }

  cloneNode() {
    return new Part(this.name);
  }

  querySelector(selector) {
    if (!this.parts.has(selector)) {
      this.parts.set(selector, new Part(selector));
    }
    return this.parts.get(selector);
  }

  append(...children) {
    this.children.push(...children);
  }

  replaceChildren(...children) {
    this.children = children;
  }

  get text() {
    const own = this.children.map((child) => (typeof child === "string" ? child : child.text));
    return [this.textContent, ...own].filter((entry) => entry !== undefined && entry !== "").join("|");
  }
}

async function visit(context, { status = 200, body = {} }) {
  const page = new Part();
  page.createElement = (name) => new Part(name);
  context.mock.method(globalThis, "fetch", async () => ({ ok: status === 200, json: async () => body }));
  globalThis.document = page;
  context.after(() => delete globalThis.document);
  delete require.cache[PAGE];
  require(PAGE);
  await setImmediate();
  return page;
}

const sync = (changes = {}) => ({ id: "a-b", dryRun: false, runs: [], items: [], report: [], ...changes });

test("a closed lock offers no way into the editor", async (context) => {
  const page = await visit(context, { body: { editor: null, syncs: [] } });
  assert.match(page.querySelector("#lock").text, /locked/);
  assert.equal(page.querySelector("#lock").children.some((child) => child.href), false);
  assert.equal(page.querySelector("#state").textContent, "No sync is active.");
});

test("flows the lock holds back are no empty list", async (context) => {
  const page = await visit(context, { body: { editor: null, held: true, syncs: [] } });
  assert.match(page.querySelector("#state").textContent, /stands still/);
});

test("an open lock links the editor", async (context) => {
  const page = await visit(context, { body: { editor: "/editor/", syncs: [] } });
  assert.equal(page.querySelector("#lock").children.find((child) => child.href).href, "/editor/");
});

test("each sync shows its runs, its waiting items and its report", async (context) => {
  const run = { startedAt: AT, finishedAt: null, cause: "notice", changes: 2, errors: 1, message: "refused" };
  const items = [
    { key: "x", state: "failed", tries: 3, nextTryAt: AT, error: "no right" },
    { key: "y", state: "waiting", tries: 1, nextTryAt: AT, error: "late" },
  ];
  const page = await visit(context, {
    body: { editor: null, syncs: [sync({ runs: [run], items, report: ["one person is not mapped"] })] },
  });
  const [section] = page.querySelector("#syncs").children;
  const rows = (table) =>
    section.querySelector(table).querySelector("tbody").children.map((row) => row.children.map((cell) => cell.textContent));

  assert.equal(section.querySelector("section").dataset.sync, "a-b");
  assert.deepEqual(rows(".runs"), [[new Date(AT).toLocaleString(), "", "notice", 2, 1, "refused"]]);
  assert.deepEqual(rows(".items").map((cells) => [cells[0], cells[3] !== ""]), [["x", false], ["y", true]]);
  assert.equal(section.querySelector(".report").text, "one person is not mapped");
});

test("a dry run is named, and an empty table stays away", async (context) => {
  const page = await visit(context, { body: { editor: null, syncs: [sync({ dryRun: true })] } });
  const [section] = page.querySelector("#syncs").children;
  assert.match(section.querySelector(".note").textContent, /nothing is changed/);
  assert.deepEqual([section.querySelector(".runs").hidden, section.querySelector(".items").hidden], [true, true]);
});

test("entries that cannot be read are no empty list", async (context) => {
  const page = await visit(context, { status: 503 });
  assert.match(page.querySelector("#state").textContent, /cannot be read/);
});
