const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const SOURCE = require.resolve("../../../../files/javascript/sky.js");
const STYLESHEET = "/_infinito/cdn/_shared/css/sky.css?version=1";
const WEATHER = {src: "/_infinito/cdn/roles/weather/latest/js/weather.js?v=1", config: {source: "https://weather.example.org", menu: false}};

class FakeNode {
  constructor(tag, attributes = {}) {
    this.tag = tag;
    this.attributes = new Map(Object.entries(attributes));
    this.children = [];
    this.isConnected = false;
    this.popoverOpen = false;
  }

  get dataset() {
    return {sky: this.getAttribute("data-sky"), mode: this.getAttribute("data-mode") ?? undefined};
  }

  getAttribute(name) {
    return this.attributes.get(name) ?? null;
  }

  setAttribute(name, value) {
    this.attributes.set(name, value);
  }

  hasAttribute(name) {
    return this.attributes.has(name);
  }

  append(child) {
    child.isConnected = true;
    this.children.push(child);
  }

  togglePopover(force) {
    this.popoverOpen = force;
  }

  find(attribute) {
    return this.children.filter((child) => child.hasAttribute(attribute));
  }
}

/**
 * Args:
 *   config: the `data-sky` configuration of the script tag.
 *   sky: the `<cosmos-sky>` element of the page, or null.
 *   readyState: the document's state when the script runs.
 *
 * Returns:
 *   The page: its root, head and body, `load()` and `idle()` to pass the two waits,
 *   `emit(name)` for a document event and `mutate(attributes)` for a change of
 *   the sky's attributes.
 */
function page({config, sky, readyState}) {
  const root = new FakeNode("html");
  const head = new FakeNode("head");
  const body = new FakeNode("body");
  const listeners = new Map();
  const windowListeners = new Map();
  const idle = [];
  const observed = [];
  const state = {sky};
  const document = {
    currentScript: new FakeNode("script", {"data-sky": JSON.stringify(config)}),
    readyState,
    documentElement: root,
    head,
    body,
    createElement: (tag) => new FakeNode(tag),
    addEventListener: (name, handler) => listeners.set(name, handler),
    querySelector: (selector) =>
      selector === "cosmos-sky" ? state.sky : (head.find("data-weather")[0] ?? null),
  };
  const sandbox = {
    JSON,
    Object,
    document,
    cosmos: {settings: {open: false, skyline: "on", horizon: "on"}},
    requestIdleCallback: (callback) => idle.push(callback),
    addEventListener: (name, handler) => windowListeners.set(name, handler),
    MutationObserver: class {
      constructor(callback) {
        this.callback = callback;
      }

      observe(node) {
        observed.push({node, callback: this.callback});
      }

      disconnect() {
        observed.length = 0;
      }
    },
  };
  sandbox.window = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(SOURCE, "utf8"), sandbox);
  return {
    root,
    head,
    body,
    cosmos: sandbox.cosmos,
    load: () => windowListeners.get("load")(),
    idle: () => idle.splice(0).forEach((callback) => callback()),
    emit: (name) => listeners.get(name)(),
    replaceSky: (node) => {
      state.sky = node;
    },
    mutate(attributes) {
      Object.entries(attributes).forEach(([name, value]) =>
        value === null ? state.sky.attributes.delete(name) : state.sky.setAttribute(name, value),
      );
      observed.filter(({node}) => node === state.sky).forEach(({callback}) => callback());
    },
  };
}

function running(options) {
  const built = page({...options, readyState: "interactive"});
  built.load();
  built.idle();
  return built;
}

const openSky = () => new FakeNode("cosmos-sky", {"data-mode": "full"});
const both = {stylesheet: STYLESHEET, horizon: true, weather: WEATHER};

test("nothing is added before the page has loaded and the browser is idle", () => {
  const sky = openSky();
  const built = page({config: both, sky, readyState: "interactive"});

  assert.equal(built.head.children.length, 0);
  built.load();
  assert.equal(built.head.children.length, 0);
  assert.equal(sky.hasAttribute("skyline"), false);
  built.idle();
  assert.equal(built.head.children[0].getAttribute("href"), STYLESHEET);
  assert.equal(sky.getAttribute("skyline"), "on");
});

test("a page that has already loaded only waits for the browser to be idle", () => {
  const sky = openSky();
  const built = page({config: both, sky, readyState: "complete"});

  assert.equal(sky.hasAttribute("skyline"), false);
  built.idle();
  assert.equal(sky.getAttribute("skyline"), "on");
});

test("the landscape brings its haze into the slot nearest to the visitor", () => {
  const sky = openSky();
  running({config: {...both, weather: null}, sky});

  assert.deepEqual(sky.children.map((child) => [child.getAttribute("class"), child.getAttribute("slot")]), [["sky-haze", "near"]]);
});

test("the haze goes when the visitor switches the hills or the ground off and comes back with them", () => {
  const sky = openSky();
  const built = running({config: {...both, weather: null}, sky});
  const hazeAfter = (choice) => {
    Object.assign(built.cosmos.settings, choice);
    built.emit("cosmos:change");
    return sky.children[0].hidden;
  };

  assert.equal(sky.children[0].hidden, false);
  assert.equal(hazeAfter({skyline: "off"}), true);
  assert.equal(hazeAfter({skyline: "on"}), false);
  assert.equal(hazeAfter({horizon: "off"}), true);
});

test("without the landscape the sky keeps its own skyline and gets no haze", () => {
  const sky = openSky();
  running({config: {...both, horizon: false}, sky});

  assert.equal(sky.hasAttribute("skyline"), false);
  assert.equal(sky.children.length, 0);
});

test("without the weather no module and no credit reach the page", () => {
  const built = running({config: {...both, weather: null}, sky: openSky()});

  assert.equal(built.head.find("data-weather").length, 0);
  assert.equal(built.root.children.length, 0);
});

test("the weather loads as a module with its source and without its menu", () => {
  const built = running({config: both, sky: openSky()});
  const [tag] = built.head.find("data-weather");

  assert.equal(tag.getAttribute("type"), "module");
  assert.equal(tag.getAttribute("src"), WEATHER.src);
  assert.deepEqual(JSON.parse(tag.getAttribute("data-weather")), WEATHER.config);
});

test("a covered sky asks for no weather until the visitor sees it", () => {
  const sky = openSky();
  sky.setAttribute("data-covered", "");
  const built = running({config: both, sky});

  assert.equal(built.head.find("data-weather").length, 0);
  built.mutate({"data-covered": null});
  assert.equal(built.head.find("data-weather").length, 1);
});

test("a sky that only lends its colors asks for no weather", () => {
  const built = running({config: both, sky: new FakeNode("cosmos-sky", {"data-mode": "colors"})});

  assert.equal(built.head.find("data-weather").length, 0);
  built.mutate({"data-mode": "full"});
  assert.equal(built.head.find("data-weather").length, 1);
});

test("the weather is loaded once however often the sky changes", () => {
  const built = running({config: both, sky: openSky()});
  built.mutate({"data-covered": ""});
  built.mutate({"data-covered": null});
  built.emit("cosmos:change");

  assert.equal(built.head.find("data-weather").length, 1);
  assert.equal(built.root.find("data-weather-credit").length, 1);
});

test("the credit of the weather is shown exactly while the panel of the sky is open", () => {
  const built = running({config: both, sky: openSky()});
  const [credit] = built.root.find("data-weather-credit");

  assert.equal(credit.popoverOpen, false);
  built.cosmos.settings.open = true;
  built.emit("cosmos:open");
  assert.equal(credit.popoverOpen, true);
  built.cosmos.settings.open = false;
  built.emit("cosmos:close");
  assert.equal(credit.popoverOpen, false);
});

test("the credit stands outside the body, which the sky hides while a visitor explores it", () => {
  const built = running({config: both, sky: openSky()});

  assert.equal(built.body.children.length, 0);
  assert.equal(built.root.find("data-weather-credit").length, 1);
});

test("a browser without popovers still gets landscape and weather", () => {
  const built = running({config: both, sky: openSky()});
  const [credit] = built.root.find("data-weather-credit");
  credit.togglePopover = undefined;

  assert.doesNotThrow(() => built.emit("cosmos:open"));
});

test("a sky that appears later is furnished when it announces itself", () => {
  const built = running({config: both, sky: null});
  const sky = openSky();
  built.replaceSky(sky);
  built.emit("cosmos:change");

  assert.equal(sky.getAttribute("skyline"), "on");
  assert.equal(built.head.find("data-weather").length, 1);
});

test("a visitor who turned the landscape off again keeps it off", () => {
  const sky = openSky();
  const built = running({config: both, sky});
  sky.setAttribute("skyline", "off");
  built.emit("cosmos:change");

  assert.equal(sky.getAttribute("skyline"), "off");
  assert.equal(sky.children.length, 1);
});
