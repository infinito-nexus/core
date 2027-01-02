const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const bar = require(path.resolve(__dirname, "../../../../../../roles/web-svc-menu/files/javascript/bar.js"));

const LABELS = {
  en: { home: "Home", legal_group: "Legal", dir: "ltr" },
  de: { home: "Startseite", dir: "ltr" },
};

function memoryStorage(initial) {
  const items = new Map(Object.entries(initial));
  return {
    getItem: (key) => (items.has(key) ? items.get(key) : null),
    setItem: (key, value) => items.set(key, String(value)),
    items,
  };
}

function hiddenHost() {
  const values = new Map();
  const host = {
    style: {
      setProperty: (name, value) => values.set(name, value),
      removeProperty: (name) => values.delete(name),
    },
  };
  const style = new EventTarget();
  bar.hideUntilStyled(host, style);
  return { style, display: () => values.get("display") };
}

test("the bar stays hidden until its style sheet is there", () => {
  const { style, display } = hiddenHost();
  assert.equal(display(), "none");
  style.dispatchEvent(new Event("load"));
  assert.equal(display(), undefined);
});

test("a style sheet that fails still leaves the legal links reachable", () => {
  const { style, display } = hiddenHost();
  style.dispatchEvent(new Event("error"));
  assert.equal(display(), undefined);
});

test("the bar returns when the app replaces the content or the whole body of its page", () => {
  const hidden = [];
  const host = { isConnected: false, style: { setProperty: (name, value) => hidden.push(`${name}:${value}`) } };
  const makeBody = () => ({
    appended: 0,
    appendChild(node) {
      this.appended += 1;
      node.isConnected = true;
    },
  });
  const doc = { body: makeBody() };
  const frames = [];
  let mutate;
  class MutationObserver {
    constructor(run) {
      mutate = run;
    }
    observe() {}
  }
  const change = () => {
    mutate();
    frames.splice(0).forEach((run) => run());
  };
  bar.keepOnPage(doc, host, { MutationObserver, requestAnimationFrame: (run) => frames.push(run) });
  change();
  assert.equal(doc.body.appended, 1);
  host.isConnected = false;
  mutate();
  assert.equal(doc.body.appended, 1);
  change();
  assert.equal(doc.body.appended, 2);
  assert.deepEqual(hidden, ["display:none", "display:none"]);
  host.isConnected = false;
  doc.body = null;
  change();
  doc.body = makeBody();
  change();
  assert.equal(doc.body.appended, 1);
});

test("the tab leaves the lower edge only where the role asks for it", () => {
  const raised = (offset) => {
    const values = new Map();
    bar.raiseTab({ style: { setProperty: (name, value) => values.set(name, value) } }, offset);
    return Object.fromEntries(values);
  };
  assert.deepEqual(raised(32), { "--menu-tab-offset": "32px" });
  assert.deepEqual(raised(0), {});
});

test("the tab leaves the window edge for the end of the page only where the role asks for it", () => {
  const docked = (wanted) => {
    const host = { dataset: {} };
    bar.dockTab(host, wanted);
    return host.dataset;
  };
  assert.deepEqual(docked(true), { tab: "docked" });
  assert.deepEqual(docked(false), {});
});

function roomOf(fullHeight) {
  let resized;
  const page = [];
  class CSSStyleSheet {
    constructor() {
      this.text = "";
    }
    replaceSync(text) {
      this.text = text;
    }
  }
  class ResizeObserver {
    constructor(run) {
      resized = run;
    }
    observe(element) {
      page.push(element);
    }
  }
  const nav = { offsetHeight: 0 };
  const own = { text: "own style of the page" };
  const doc = { adoptedStyleSheets: [own] };
  const reserved = bar.reserveRoom(doc, { CSSStyleSheet, ResizeObserver }, nav, fullHeight);
  assert.equal(reserved, true);
  assert.deepEqual(page, [nav]);
  assert.equal(doc.adoptedStyleSheets[0], own);
  return (height) => {
    nav.offsetHeight = height;
    resized();
    return doc.adoptedStyleSheets[1].text;
  };
}

test("an open bar reserves its own height at the end of the page, a folded one gives it back", () => {
  const roomAt = roomOf("");
  assert.match(roomAt(40), /^html \{[^}]*padding-bottom: 40px !important;[^}]*\}$/);
  assert.match(roomAt(56), /padding-bottom: 56px !important;/);
  assert.equal(roomAt(0), "");
});

test("elements the role sizes by the window end above the open bar", () => {
  const roomAt = roomOf(".pane, .side");
  const [, rules] = roomAt(40).match(/:is\(\.pane, \.side\) \{([^}]*)\}$/);
  assert.deepEqual(
    [...rules.matchAll(/((?:min-|max-)?height): calc\(100dvh - 40px\) !important/g)].map(([, name]) => name),
    ["height", "min-height", "max-height"],
  );
  assert.equal(roomAt(0), "");
});

test("a browser without constructable style sheets keeps the bar and its legal links", () => {
  const doc = { adoptedStyleSheets: [] };
  assert.equal(bar.reserveRoom(doc, {}, { offsetHeight: 40 }, ""), false);
  assert.equal(bar.reserveRoom(doc, { CSSStyleSheet: class {} }, { offsetHeight: 40 }, ""), false);
  assert.deepEqual(doc.adoptedStyleSheets, []);
});

test("the first preferred language with labels wins, English otherwise", () => {
  assert.equal(bar.pickLanguage(LABELS, ["fr-FR", "de-AT", "en"]), "de");
  assert.equal(bar.pickLanguage(LABELS, ["fr"]), "en");
  assert.equal(bar.pickLanguage(LABELS, []), "en");
});

test("a label missing in the language falls back to English", () => {
  const translate = bar.makeTranslator(LABELS, "de");
  assert.equal(translate("home"), "Startseite");
  assert.equal(translate("legal_group"), "Legal");
  assert.equal(bar.entryText({ name: "Chess" }, translate), "Chess");
});

test("an entry without an address shows its identifier", () => {
  const translate = bar.makeTranslator(LABELS, "de");
  const matrix = { name: "Matrix", identifier: "@contact:example.org" };
  assert.equal(bar.entryText(matrix, translate), "Matrix: @contact:example.org");
  assert.equal(bar.entryText({ ...matrix, url: "https://chat.example" }, translate), "Matrix");
});

test("an entry anchored to the site points at this site's section", () => {
  const privacy = { url: "https://html.example/privacy.html", anchor: "site" };
  assert.equal(bar.entryHref(privacy, "cloud.example"), "https://html.example/privacy.html#cloud.example");
  assert.equal(bar.entryHref({ url: "https://docs.example" }, "cloud.example"), "https://docs.example");
  assert.equal(bar.entryHref({}, "cloud.example"), "");
});

test("the legal group is split from the other entries", () => {
  const { legal, rest } = bar.splitEntries([{ id: "home" }, { id: "legal" }, { id: "contact" }]);
  assert.deepEqual(legal.map((entry) => entry.id), ["legal"]);
  assert.deepEqual(rest.map((entry) => entry.id), ["home", "contact"]);
});

test("the stored fold state outranks the role's start, which applies only without one", () => {
  assert.equal(bar.startFolded(memoryStorage({}), true), true);
  assert.equal(bar.startFolded(memoryStorage({}), false), false);
  assert.equal(bar.startFolded(memoryStorage({ [bar.FOLD_KEY]: "0" }), true), false);
  assert.equal(bar.startFolded(memoryStorage({ [bar.FOLD_KEY]: "1" }), false), true);
});

test("remembering the fold state writes only the bar's own key", () => {
  const storage = memoryStorage({});
  assert.equal(bar.rememberFolded(storage, true), true);
  assert.deepEqual([...storage.items.entries()], [[bar.FOLD_KEY, "1"]]);
});

test("a blocked storage neither breaks the start nor the toggle", () => {
  const blocked = {
    getItem() {
      throw new Error("denied");
    },
    setItem() {
      throw new Error("denied");
    },
  };
  assert.equal(bar.startFolded(blocked, true), true);
  assert.equal(bar.rememberFolded(blocked, false), false);
});

test("a browser that refuses the storage itself still starts and folds the bar", () => {
  const scope = {
    get localStorage() {
      throw new Error("denied");
    },
  };
  const storage = bar.openStorage(scope);
  assert.equal(bar.startFolded(storage, true), true);
  assert.equal(bar.startFolded(storage, false), false);
  assert.equal(bar.rememberFolded(storage, true), false);
});

test("a known icon class maps to its own path, an unknown one to the dot", () => {
  assert.notEqual(bar.iconPath("fa-solid fa-house"), bar.iconPath("fa-solid fa-unknown"));
  assert.equal(bar.iconPath("fa-solid fa-unknown"), bar.iconPath(""));
});
