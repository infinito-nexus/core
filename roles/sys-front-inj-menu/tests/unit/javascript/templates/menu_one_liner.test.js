// covers: roles/sys-front-inj-menu/templates/menu_one_liner.js.j2

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const TEMPLATE = path.join(__dirname, "..", "..", "..", "..", "templates", "menu_one_liner.js.j2");

test("the bar starts once the page is parsed, folded, raised and docked as the role says", () => {
  for (const [folded, offset, docked] of [[true, 32, false], [true, 0, true], [false, 0, false]]) {
    const script = fs
      .readFileSync(TEMPLATE, "utf8")
      .replace(/\{\{.*?\}\}/g, (expression) => JSON.stringify(expression.includes("tab_offset") ? offset : folded))
      .replace(/\{% if .*?%\}(.*?)\{% endif %\}/g, (_, option) => (docked ? option : ""));
    const listeners = {};
    const starts = [];
    vm.runInNewContext(script, {
      document: { addEventListener: (name, run) => (listeners[name] = run) },
      initPlatformBar: (options) => starts.push({ ...options }),
    });
    assert.deepEqual(starts, []);
    listeners.DOMContentLoaded();
    assert.deepEqual(starts, [{ folded, tabOffset: offset, ...(docked && { tabDocked: true }) }]);
  }
});
