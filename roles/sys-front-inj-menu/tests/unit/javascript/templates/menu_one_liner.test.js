// covers: roles/sys-front-inj-menu/templates/menu_one_liner.js.j2

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const TEMPLATE = path.join(__dirname, "..", "..", "..", "..", "templates", "menu_one_liner.js.j2");
const PANES = '.pane, [class~="h-[100dvh]"]';

function render(settings) {
  const named = (expression) => settings[expression.match(/services\.menu\.(\w+)/)[1]];
  return fs
    .readFileSync(TEMPLATE, "utf8")
    .replace(/\{% if (.*?) %\}(.*?)\{% endif %\}/g, (_, condition, option) => (named(condition) ? option : ""))
    .replace(/\{\{.*?\}\}/g, (expression) => JSON.stringify(named(expression)));
}

test("the bar starts once the page is parsed, as the settings of the role say", () => {
  for (const [settings, expected] of [
    [{ folded: true, tab_offset: 32 }, { folded: true, tabOffset: 32 }],
    [{ folded: true, tab_offset: 0, tab_docked: true }, { folded: true, tabOffset: 0, tabDocked: true }],
    [{ folded: false, tab_offset: 0, full_height: PANES }, { folded: false, tabOffset: 0, fullHeight: PANES }],
    [{ folded: false, tab_offset: 0 }, { folded: false, tabOffset: 0 }],
  ]) {
    const listeners = {};
    const starts = [];
    vm.runInNewContext(render(settings), {
      document: { addEventListener: (name, run) => (listeners[name] = run) },
      initPlatformBar: (options) => starts.push({ ...options }),
    });
    assert.deepEqual(starts, []);
    listeners.DOMContentLoaded();
    assert.deepEqual(starts, [expected]);
  }
});
