const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SOURCE = path.join(
  __dirname,
  "..", "..", "..", "..", "..", "..",
  "roles", "web-app-dashboard", "files", "javascript", "handlers.js",
);

function element(attributes, { parent = null, next = null } = {}) {
  const el = {
    attributes,
    parentElement: parent,
    nextElementSibling: next,
    style: {},
    hasAttribute: (name) => Object.hasOwn(attributes, name),
    getAttribute: (name) => (Object.hasOwn(attributes, name) ? attributes[name] : null),
    matches: (selector) =>
      selector.split(",").some((part) => el.hasAttribute(part.trim().replace(/^\[|\]$/g, ""))),
    closest(selector) {
      let current = el;
      while (current && !current.matches(selector)) {
        current = current.parentElement;
      }
      return current;
    },
  };
  return el;
}

function load() {
  const calls = [];
  const record = (name) => (...args) => {
    calls.push([name, ...args]);
  };
  const listeners = {};
  const document = {
    addEventListener: (type, handler, capture) => {
      listeners[type] = { handler, capture };
    },
  };
  const window = {
    toggleFullscreen: record("toggleFullscreen"),
    openIframeInNewTab: record("openIframeInNewTab"),
    setFullWidth: record("setFullWidth"),
    initFullWidthFromUrl: () => false,
    openDynamicPopup: record("openDynamicPopup"),
    closeAllModals: record("closeAllModals"),
    print: record("print"),
    location: { reload: record("reload") },
  };
  vm.runInNewContext(fs.readFileSync(SOURCE, "utf8"), { document, window });
  return { calls, listeners, fire: (type, target) => listeners[type].handler({ target }) };
}

test("the listeners sit on document and capture, so stopped clicks and image errors still reach them", () => {
  const { listeners } = load();

  assert.deepEqual(Object.keys(listeners).sort(), ["click", "error"]);
  assert.equal(listeners.click.capture, true);
  assert.equal(listeners.error.capture, true);
});

test("every menu call the port-ui configuration knows runs its function", () => {
  const expected = {
    "toggleFullscreen()": ["toggleFullscreen"],
    "openIframeInNewTab()": ["openIframeInNewTab"],
    "location.reload(true)": ["reload", true],
    "window.print()": ["print"],
    "setFullWidth(!initFullWidthFromUrl())": ["setFullWidth", true],
  };
  for (const [call, result] of Object.entries(expected)) {
    const { calls, fire } = load();
    fire("click", element({ "data-portui-onclick": call }));
    assert.deepEqual(calls, [result], call);
  }
});

test("a click on the icon inside a menu entry counts for the entry", () => {
  const { calls, fire } = load();
  const entry = element({ "data-portui-onclick": "toggleFullscreen()" });

  fire("click", element({}, { parent: entry }));

  assert.deepEqual(calls, [["toggleFullscreen"]]);
});

test("an unknown menu call fails loudly and is never evaluated", () => {
  for (const call of ["zoomPage(1.1)", "toggleFullscreen();alert(1)", "constructor", ""]) {
    const { calls, fire } = load();
    assert.throws(
      () => fire("click", element({ "data-portui-onclick": call })),
      (error) => error.message.includes(JSON.stringify(call)),
      call,
    );
    assert.deepEqual(calls, []);
  }
});

test("a popup entry hands its whole item to port-ui", () => {
  const { calls, fire } = load();
  const item = { name: "Matrix", identifier: "@contact:example.org", info: "it's <b>&amp;</b> \"here\"" };

  fire("click", element({ "data-portui-popup": JSON.stringify(item) }));

  assert.equal(calls.length, 1);
  assert.equal(calls[0][0], "openDynamicPopup");
  assert.equal(JSON.stringify(calls[0][1]), JSON.stringify(item));
});

test("the close button of the popup closes every modal", () => {
  const { calls, fire } = load();

  fire("click", element({ "data-portui-close-modals": "" }));

  assert.deepEqual(calls, [["closeAllModals"]]);
});

test("a click elsewhere does nothing", () => {
  const { calls, fire } = load();

  fire("click", element({ href: "/" }));

  assert.deepEqual(calls, []);
});

test("a card image that fails gives way to the icon class behind it", () => {
  const { fire } = load();
  const icon = element({ class: "fa-solid fa-cube" });
  icon.style.display = "none";
  const image = element({ "data-portui-image-fallback": "" }, { next: icon });

  fire("error", image);

  assert.equal(image.style.display, "none");
  assert.equal(icon.style.display, "inline-block");
});

test("a card image without an icon class is only hidden", () => {
  const { fire } = load();
  const image = element({ "data-portui-image-fallback": "" });

  fire("error", image);

  assert.equal(image.style.display, "none");
});

test("a failing logo or script keeps its own display", () => {
  const { fire } = load();
  const logo = element({ alt: "logo" });

  fire("error", logo);

  assert.deepEqual(logo.style, {});
});
