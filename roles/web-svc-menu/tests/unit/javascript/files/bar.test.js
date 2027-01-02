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

test("the page learns the height of the bar once its style sheet is there, and the list of its own sheets does not change then", () => {
  const own = { text: "sheet of the page" };
  const doc = { adoptedStyleSheets: [own] };
  const host = {};
  const style = new EventTarget();
  const scope = {
    CSSStyleSheet: class {
      replaceSync(text) {
        this.text = text;
      }
    },
    getComputedStyle: (element) => ({ getPropertyValue: (name) => (element === host && name === "--menu-height" ? "40px" : "") }),
  };
  bar.tellHeight(doc, host, style, scope);
  const sheets = [...doc.adoptedStyleSheets];
  assert.deepEqual(sheets.map((sheet) => sheet.text), [own.text, undefined]);
  style.dispatchEvent(new Event("load"));
  style.dispatchEvent(new Event("load"));
  assert.equal(doc.adoptedStyleSheets.length, sheets.length);
  assert.equal(doc.adoptedStyleSheets.every((sheet, index) => sheet === sheets[index]), true);
  assert.deepEqual(doc.adoptedStyleSheets.map((sheet) => sheet.text), [own.text, "html { --menu-strip: 40px; }"]);
});

test("the page learns the height of the bar also in a browser that cannot construct a style sheet", () => {
  const added = [];
  const doc = { createElement: (name) => ({ name }), head: { appendChild: (element) => added.push(element) } };
  const style = new EventTarget();
  const scope = {
    CSSStyleSheet: class {
      constructor() {
        throw new TypeError("Illegal constructor");
      }
    },
    getComputedStyle: () => ({ getPropertyValue: () => "40px" }),
  };
  bar.tellHeight(doc, {}, style, scope);
  style.dispatchEvent(new Event("load"));
  assert.deepEqual(added, [{ name: "style", textContent: "html { --menu-strip: 40px; }" }]);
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

test("the stylesheet carries the version of the script, so a browser never pairs a new script with an old style", () => {
  const address = (query) => bar.stylesheetAddress(`https://app.example.test/cdn/js/bar.js${query}`);
  assert.equal(address("?version=7"), "https://app.example.test/cdn/css/bar.css?version=7");
  assert.equal(address(""), "https://app.example.test/cdn/css/bar.css");
});

test("a known icon class maps to its own path, an unknown one to the dot", () => {
  assert.notEqual(bar.iconPath("fa-solid fa-house"), bar.iconPath("fa-solid fa-unknown"));
  assert.equal(bar.iconPath("fa-solid fa-unknown"), bar.iconPath(""));
});
