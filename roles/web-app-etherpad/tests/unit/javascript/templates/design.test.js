const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const SOURCE = path.join(PROJECT_ROOT, "roles/web-app-etherpad/templates/design.js");

const FOLLOWS_THE_SYSTEM = undefined;

function open({ classes, autoDark }) {
  const state = { classes: new Set(classes), attributes: { "data-design-theme": "stale" } };
  if (autoDark) state.attributes["data-auto-dark"] = "";
  const documentElement = {
    classList: { contains: (name) => state.classes.has(name) },
    hasAttribute: (name) => name in state.attributes,
    setAttribute: (name, value) => {
      state.attributes[name] = value;
    },
    removeAttribute: (name) => {
      delete state.attributes[name];
    },
  };
  const observers = [];
  class MutationObserver {
    constructor(callback) {
      this.callback = callback;
    }
    observe(target, { attributeFilter }) {
      assert.equal(target, documentElement);
      observers.push({ callback: this.callback, attributeFilter });
    }
  }
  vm.runInNewContext(fs.readFileSync(SOURCE, "utf8"), { document: { documentElement }, MutationObserver });
  return {
    theme: () => state.attributes["data-design-theme"],
    change(attribute, apply) {
      apply(state);
      observers
        .filter(({ attributeFilter }) => attributeFilter.includes(attribute))
        .forEach(({ callback }) => callback());
    },
  };
}

test("the pad and the frames of the editor take the mode Etherpad shows", () => {
  assert.equal(open({ classes: ["super-dark-editor", "dark-background"], autoDark: false }).theme(), "dark");
  assert.equal(open({ classes: ["super-light-editor"], autoDark: false }).theme(), "light");
});

test("the switch of the pad changes the design at once", () => {
  const pad = open({ classes: ["super-light-editor"], autoDark: false });
  pad.change("class", ({ classes }) => classes.add("super-dark-editor"));
  assert.equal(pad.theme(), "dark");
  pad.change("class", ({ classes }) => classes.delete("super-dark-editor"));
  assert.equal(pad.theme(), "light");
});

test("the start page follows the system until light mode was chosen in a pad", () => {
  const start = open({ classes: [], autoDark: true });
  assert.equal(start.theme(), FOLLOWS_THE_SYSTEM);
  start.change("data-auto-dark", ({ attributes }) => delete attributes["data-auto-dark"]);
  assert.equal(start.theme(), "light");
});

test("the administration has no dark mode and stays light", () => {
  assert.equal(open({ classes: [], autoDark: false }).theme(), "light");
});
