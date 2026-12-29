// covers: roles/sys-front-inj-legal/templates/consent.js.j2

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const { answeredCookies } = require(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/consent.js"),
);

const TEMPLATE = path.join(__dirname, "..", "..", "..", "..", "templates", "consent.js.j2");
const DIALOG = "infinito-consent";
const NOTICE = "infinito-ai-notice";
const SETTINGS = "infinito-consent-settings";
const LABELS = {
  en: {
    ai_notice_text: "ai",
    category_preferences: "comfort",
    category_statistics: "counting",
    consent_allow: "allow",
    consent_allow_all: "allow all",
    consent_allow_preferences: "allow comfort",
    consent_decline: "decline",
    consent_decline_all: "decline all",
    consent_decline_preferences: "decline comfort",
    consent_inform_text: "only informs",
    consent_measured: "a measurement",
    consent_ok: "ok",
    consent_preferences_about: "comfort settings",
    consent_save: "save",
    consent_scope: "every site",
    consent_statistics_about: "own statistics",
    legal_ai: "ai page",
    legal_cookies: "cookie settings",
    legal_imprint: "imprint",
    legal_privacy: "privacy",
  },
  de: { consent_allow: "erlauben", consent_decline: "ablehnen", consent_ok: "gut" },
};
const CONFIG = {
  cookie: "consent",
  domain: "example.test",
  endpoint: "/consent",
  measured: true,
  popup: true,
  remove: ["_pk_id.*"],
  remove_keys: { local_storage: ["device*"], session_storage: ["visit"] },
  statistics: { before: "none", after: "full" },
};
const OLDER = {
  cookie: "consent",
  endpoint: "/consent",
  domain: "example.test",
  cookies_url: "https://html.example.test/cookies.html",
  imprint_url: "https://html.example.test/imprint.html",
  privacy_url: "https://html.example.test/privacy.html",
  ai_url: "",
  selector: "",
  popup: true,
  statistics: { before: "none", after: "full" },
  measured: true,
  remove: ["_pk_id.*"],
};
const ASKING = {
  ...CONFIG,
  consent: {
    ask: ["statistics", "preferences"],
    remove: { cookie: ["language", "view*"], local_storage: ["recent*"], session_storage: ["scroll*"] },
    keep: { cookie: ["view-token"], local_storage: ["recent-draft-*"], session_storage: [] },
  },
};
const VISIT = { settings: CONFIG, config: {}, cookies: {}, stores: { localStorage: {}, sessionStorage: {} }, language: "en-GB", framed: false, drawn: true, choosing: false, answer: Promise.resolve() };
const settled = () => new Promise((resolve) => setImmediate(resolve));

class Element {
  constructor(tag) {
    this.tag = tag;
    this.style = {};
    this.children = [];
    this.attributes = {};
    this.listeners = {};
  }

  setAttribute(name, value) {
    this.attributes[name] = value;
  }

  addEventListener(name, run) {
    this.listeners[name] = run;
  }

  appendChild(child) {
    child.parent = this;
    this.children.push(child);
  }

  remove() {
    this.parent.children = this.parent.children.filter((child) => child !== this);
  }

  all() {
    return this.children.flatMap((child) => [child, ...child.all()]);
  }

  querySelector(selector) {
    if (selector.endsWith(":checked")) return this.all().find((child) => child.checked) || null;
    const attribute = selector.match(/^\[(.+)\]$/);
    return this.all().find((child) => (attribute ? attribute[1] in child.attributes : child.tag === selector)) || null;
  }

  focus() {}
}

/**
 * @param {object} held the keys of one storage area
 * @returns {object} the same keys behind the interface of the browser
 */
function storageArea(held) {
  return Object.defineProperty(held, "removeItem", { value: (key) => delete held[key], configurable: true });
}

/**
 * @param {object} options settings of the site, single overrides of them, cookies the browser holds, its two storage areas or the error it answers them with, preferred language, whether the page is framed, whether its footer is drawn before the script runs, whether it is the page with the cookie settings, answer of the consent log
 * @returns {object} the page after the script ran: its cookies, logged choices, reload count, pending timers and elements
 */
function loadPage(options) {
  const { settings, config, cookies, stores, language, framed, drawn, choosing, answer } = { ...VISIT, ...options };
  const script = fs
    .readFileSync(TEMPLATE, "utf8")
    .replace(/\{%-[\s\S]*?-%\}/g, "")
    .replace(/\{\{.*?\}\}/g, JSON.stringify(LABELS));
  const jar = new Map(Object.entries(cookies));
  const body = new Element("body");
  const place = new Element("footer");
  if (choosing) body.appendChild(Object.assign(new Element("div"), { id: SETTINGS }));
  const page = { jar, body, place: drawn ? place : null, logged: [], reloads: 0, timers: [], observers: [] };
  const clicked = [];
  const document = {
    body,
    readyState: "complete",
    currentScript: { getAttribute: () => JSON.stringify({ ...settings, ...config }) },
    createElement: (tag) => new Element(tag),
    createTextNode: (textContent) => Object.assign(new Element("#text"), { textContent }),
    addEventListener: (name, run) => name === "click" && clicked.push(run),
    getElementById: (id) => body.all().find((element) => element.id === id) || null,
    querySelector: (selector) => (selector === "footer" ? page.place : null),
    get cookie() {
      return [...jar].map(([name, value]) => `${name}=${value}`).join("; ");
    },
    set cookie(line) {
      const [pair, ...rest] = line.split("; ");
      const cut = pair.indexOf("=");
      if (rest.includes("max-age=0")) {
        jar.delete(pair.slice(0, cut));
      } else {
        jar.set(pair.slice(0, cut), pair.slice(cut + 1));
      }
    },
  };
  const leaving = [];
  const window = {
    crypto: { randomUUID: () => "id-1" },
    addEventListener: (name, run) => name === "pagehide" && leaving.push(run),
    setTimeout: (run) => page.timers.push(run),
    fetch(url) {
      page.logged.push(new URL(url, "https://app.example.test").searchParams.get("choice"));
      return answer;
    },
  };
  for (const area of ["localStorage", "sessionStorage"]) {
    Object.defineProperty(window, area, {
      get() {
        if (stores instanceof Error) throw stores;
        return storageArea(stores[area]);
      },
    });
  }
  window.self = window;
  window.top = framed ? {} : window;
  const location = { hostname: "app.example.test", href: "https://app.example.test/", protocol: "https:", reload: () => (page.reloads += 1) };
  class MutationObserver {
    constructor(run) {
      this.run = run;
    }

    observe() {
      page.observers.push(this.run);
    }
  }
  vm.runInNewContext(script, { document, window, location, MutationObserver, URL, navigator: { languages: [language] } });
  page.follow = (href) => {
    let followed = true;
    const event = { composedPath: () => [new Element("span"), { href }, body], preventDefault: () => (followed = false) };
    clicked.forEach((run) => run(event));
    return followed;
  };
  page.draw = () => {
    page.place = new Element("footer");
    page.observers.forEach((run) => run());
  };
  page.leave = () => leaving.forEach((run) => run());
  page.dialog = () => document.getElementById(DIALOG);
  page.notice = () => document.getElementById(NOTICE);
  page.click = (label) => body.all().find((element) => element.textContent === label).listeners.click();
  page.inputs = () => body.all().filter((element) => element.tag === "input");
  page.pick = (category, value) => {
    page.inputs().find((element) => element.name === category && element.value === value).checked = true;
  };
  return page;
}

/**
 * @returns {object} the browser storage and the cookies an application with comfort settings, a draft and statistics of its own holds
 */
function held() {
  return {
    cookies: { language: "de", session: "s", "view-token": "t" },
    stores: {
      localStorage: { "recent-searches": "a", "recent-draft-1": "b", "device-1": "c", theme: "d" },
      sessionStorage: { "scroll-1": "e", tab: "f" },
    },
  };
}

/**
 * @param {object} page the page {@link loadPage} returned
 * @param {object} stores its two storage areas
 * @returns {string[]} the comfort settings the browser still holds
 */
function comfort(page, stores) {
  const keys = [...page.jar.keys(), ...Object.keys(stores.localStorage), ...Object.keys(stores.sessionStorage)];
  return keys.filter((key) => ["language", "recent-searches", "scroll-1"].includes(key));
}

/**
 * @param {object} page the page {@link loadPage} returned
 * @param {object} stores its two storage areas
 */
function useApplication(page, stores) {
  page.jar.set("language", "en");
  stores.localStorage["recent-searches"] = "g";
  stores.sessionStorage["scroll-1"] = "h";
}

test("declining removes the statistics cookies, stores and logs the choice", () => {
  const page = loadPage({ cookies: { "_pk_id.1": "a", session: "b" } });
  page.click("decline");
  assert.deepEqual([...page.jar.keys()].sort(), ["consent", "session"]);
  assert.deepEqual(page.logged, ["statistics:declined"]);
  assert.equal(page.dialog(), null);
});

test("a choice made on another site removes this site's statistics cookies only when it declined", () => {
  for (const [label, kept] of [["decline", false], ["allow", true]]) {
    const elsewhere = loadPage();
    elsewhere.click(label);
    const page = loadPage({ cookies: { ...Object.fromEntries(elsewhere.jar), "_pk_id.1": "a" } });
    assert.equal(page.jar.has("_pk_id.1"), kept);
  }
});

test("declining removes the statistics keys of the browser storage and keeps every other one", () => {
  const stores = {
    localStorage: { "device-1": "a", visit: "b", theme: "c" },
    sessionStorage: { visit: "d", "device-1": "e" },
  };
  loadPage({ stores }).click("decline");
  assert.deepEqual(stores, { localStorage: { visit: "b", theme: "c" }, sessionStorage: { "device-1": "e" } });
});

test("the cookie settings let a visitor decline the statistics of the apps without Matomo", () => {
  const stores = { localStorage: { "device-1": "a", theme: "b" }, sessionStorage: {} };
  const config = { measured: false, statistics: { before: "none", after: "none" } };
  const page = loadPage({ config, stores, choosing: true });
  page.body.all().find((element) => element.value === "0").checked = true;
  page.click("save");
  assert.deepEqual(stores.localStorage, { theme: "b" });
  assert.deepEqual(page.logged, ["statistics:declined"]);
});

test("a site whose settings are older than the script removes its statistics cookies at the decline and on every later page", () => {
  const cookies = { "_pk_id.1": "a", session: "b" };
  const page = loadPage({ settings: OLDER, cookies });
  page.click("decline");
  assert.deepEqual([...page.jar.keys()].sort(), ["consent", "session"]);
  assert.deepEqual(page.logged, ["statistics:declined"]);
  const later = loadPage({ settings: OLDER, cookies: { ...cookies, ...Object.fromEntries(page.jar) } });
  assert.deepEqual([...later.jar.keys()].sort(), ["consent", "session"]);
  assert.equal(later.dialog(), null);
});

test("a browser that refuses its storage still stores and logs the choice", () => {
  const page = loadPage({ stores: Object.assign(new Error("blocked"), { name: "SecurityError" }) });
  page.click("decline");
  assert.ok(page.jar.has("consent"));
  assert.deepEqual(page.logged, ["statistics:declined"]);
});

test("declining reloads the page only when it was measured before the choice", async () => {
  for (const [before, reloads] of [["none", 0], ["limited", 1]]) {
    const page = loadPage({ config: { statistics: { before, after: "full" } } });
    page.click("decline");
    await settled();
    assert.equal(page.reloads, reloads);
  }
});

test("the reload waits until the consent log answered, and a log that fails does not hold it back", async () => {
  let respond;
  const waiting = loadPage({ answer: new Promise((resolve) => (respond = resolve)) });
  waiting.click("allow");
  await settled();
  assert.equal(waiting.reloads, 0);
  respond();
  await settled();
  assert.equal(waiting.reloads, 1);

  const failing = loadPage({ answer: Promise.reject(new Error("offline")) });
  failing.click("allow");
  await settled();
  assert.equal(failing.reloads, 1);
});

test("a log that never answers holds the reload back only until the limit", async () => {
  const page = loadPage({
    answer: new Promise(() => {}),
    config: { statistics: { before: "limited", after: "full" } },
  });
  page.click("decline");
  await settled();
  assert.equal(page.reloads, 0);
  page.timers.forEach((run) => run());
  await settled();
  assert.equal(page.reloads, 1);
});

test("the visitor of the browser tests has answered the popup and the AI notice", () => {
  const facts = { consent_cookie: { name: CONFIG.cookie, domains: [CONFIG.domain] } };
  const [{ name, value }] = answeredCookies(JSON.stringify(facts));
  const page = loadPage({ settings: ASKING, config: { ai_url: "https://html.example.test/ai.html" }, cookies: { [name]: value } });
  assert.equal(page.dialog(), null);
  assert.equal(page.notice(), null);
});

test("allowing keeps every cookie and reloads the page, so the statistics start", async () => {
  const page = loadPage({ cookies: { "_pk_id.1": "a" } });
  page.click("allow");
  await settled();
  assert.ok(page.jar.has("_pk_id.1"));
  assert.deepEqual(page.logged, ["statistics:granted"]);
  assert.equal(page.reloads, 1);
});

test("a stored choice is read back and the question is not asked again", () => {
  for (const label of ["allow", "decline"]) {
    const first = loadPage();
    first.click(label);
    assert.equal(loadPage({ cookies: Object.fromEntries(first.jar) }).dialog(), null);
  }
});

test("a visitor who was only informed is asked once statistics need consent", () => {
  const informed = loadPage({ config: { measured: false } });
  informed.click("ok");
  assert.deepEqual(informed.logged, ["informed"]);
  const cookies = Object.fromEntries(informed.jar);
  assert.equal(loadPage({ config: { measured: false }, cookies }).dialog(), null);
  assert.notEqual(loadPage({ cookies }).dialog(), null);
});

test("a framed page leaves the question to the page around it", () => {
  assert.equal(loadPage({ framed: true }).dialog(), null);
});

test("a German browser gets the German buttons, any other one the English", () => {
  assert.doesNotThrow(() => loadPage({ language: "de-AT" }).click("erlauben"));
  assert.doesNotThrow(() => loadPage({ language: "fr-FR" }).click("allow"));
});

test("the AI notice stays away once confirmed and keeps the statistics open", () => {
  const config = { ai_url: "https://html.example.test/ai.html" };
  const page = loadPage({ config });
  page.notice().querySelector("button").listeners.click();
  const next = loadPage({ config, cookies: Object.fromEntries(page.jar) });
  assert.equal(next.notice(), null);
  assert.notEqual(next.dialog(), null);
});

test("switching the popup off keeps the legal links and the AI notice", () => {
  const page = loadPage({
    config: {
      popup: false,
      selector: "footer",
      imprint_url: "https://html.example.test/imprint.html",
      ai_url: "https://html.example.test/ai.html",
    },
  });
  assert.equal(page.dialog(), null);
  assert.equal(page.place.children.length, 1);
  assert.notEqual(page.notice(), null);
});

test("a footer the app draws after the script ran, or draws anew, gets the native entry once", () => {
  const config = { selector: "footer", imprint_url: "https://html.example.test/imprint.html" };
  const page = loadPage({ config, drawn: false });
  for (const round of ["first", "anew"]) {
    page.draw();
    page.observers.forEach((run) => run());
    assert.deepEqual(page.place.children.map((link) => link.textContent), ["imprint"], round);
  }
});

test("no page keeps a comfort setting before the answer or after a decline, and no other entry is lost", () => {
  for (const decline of [false, true]) {
    const { cookies, stores } = held();
    const page = loadPage({ settings: ASKING, cookies: { ...cookies, consent: "id-0~statistics=1~seen=1" }, stores });
    assert.deepEqual(comfort(page, stores), []);
    if (decline) page.click("decline comfort");
    useApplication(page, stores);
    page.leave();
    assert.deepEqual(comfort(page, stores), []);
    assert.deepEqual([...page.jar.keys()].sort(), ["consent", "session", "view-token"]);
    assert.deepEqual(stores.localStorage, { "recent-draft-1": "b", "device-1": "c", theme: "d" });
    assert.deepEqual(stores.sessionStorage, { tab: "f" });
  }
});

test("allowed comfort settings stay while the visitor leaves the page and opens the next one", () => {
  const { cookies, stores } = held();
  const page = loadPage({ settings: ASKING, cookies, stores });
  page.click("allow all");
  useApplication(page, stores);
  page.leave();
  const next = loadPage({ settings: ASKING, cookies: Object.fromEntries(page.jar), stores });
  assert.deepEqual(comfort(next, stores).sort(), ["language", "recent-searches", "scroll-1"]);
  assert.equal(next.dialog(), null);
});

test("an answer given on another site of the instance decides about the comfort settings of this one", () => {
  for (const [label, kept] of [["decline all", 0], ["allow all", 3]]) {
    const elsewhere = loadPage({ settings: ASKING });
    elsewhere.click(label);
    const { cookies, stores } = held();
    const page = loadPage({ settings: ASKING, cookies: { ...cookies, ...Object.fromEntries(elsewhere.jar) }, stores });
    assert.equal(comfort(page, stores).length, kept, label);
    assert.equal(page.dialog(), null);
  }
});

test("a visitor who decided about statistics before is asked about the comfort settings alone, and the old answer stays", async () => {
  for (const [old, statistics] of [["1", "granted"], ["0", "declined"]]) {
    const page = loadPage({ settings: ASKING, cookies: { consent: `id-0~statistics=${old}~seen=1~ai=1` } });
    const offered = page.dialog().all().filter((element) => element.tag === "button");
    assert.deepEqual(offered.map((element) => element.textContent), ["decline comfort", "allow comfort"]);
    page.click("allow comfort");
    await settled();
    assert.equal(page.jar.get("consent").split("~")[0], "id-0");
    assert.deepEqual(page.logged, [`statistics:${statistics},preferences:granted`]);
    assert.equal(page.reloads, 0);
    assert.equal(loadPage({ settings: ASKING, cookies: Object.fromEntries(page.jar) }).dialog(), null);
  }
});

test("the window explains all the answer decides on every site of the instance, also a measurement this site has none of", () => {
  const answered = { consent: "id-0~statistics=1~seen=1" };
  const unmeasured = { measured: false, statistics: { before: "none", after: "none" } };
  const everywhere = "every site";
  const nothing = { cookie: [], local_storage: [], session_storage: [] };
  for (const [config, cookies, said] of [
    [{}, {}, ["own statistics", "a measurement", "comfort settings", everywhere]],
    [{ measured: false }, {}, ["own statistics", "a measurement", "comfort settings", everywhere]],
    [unmeasured, {}, ["own statistics", "comfort settings", everywhere]],
    [{}, answered, ["comfort settings", everywhere]],
    [{ consent: { ask: [], remove: nothing, keep: nothing } }, {}, ["only informs"]],
  ]) {
    const words = loadPage({ settings: ASKING, config, cookies }).dialog().all().map((element) => element.textContent).join(" ");
    const topics = ["own statistics", "a measurement", "comfort settings", everywhere, "only informs"];
    assert.deepEqual(topics.filter((topic) => words.includes(topic)), said);
  }
});

test("each box of the window and of the settings page names its category", () => {
  const picking = loadPage({ settings: ASKING }).inputs();
  assert.deepEqual(picking.map(({ parent }) => parent.children[1].textContent.trim()), ["counting", "comfort"]);
  const choosing = loadPage({ settings: ASKING, choosing: true }).inputs();
  assert.deepEqual(choosing.map(({ parent }) => parent.parent.children[0].textContent), ["counting", "counting", "comfort", "comfort"]);
});

test("a site the settings page cannot reach opens its own window behind the link to the settings, with the popup off as well", () => {
  const settings = "https://html.example.test/cookies.html";
  for (const popup of [true, false]) {
    const config = { popup, cookies_url: settings, domain: "other.test" };
    const { cookies, stores } = held();
    const page = loadPage({ settings: ASKING, config, cookies: { ...cookies, consent: "id-0~statistics=1~preferences=1~seen=1" }, stores });
    assert.equal(page.dialog(), null);
    assert.equal(page.follow(settings), true, "the cookie list stays a link");
    assert.equal(page.dialog(), null);
    assert.equal(page.follow(`${settings}#settings`), false);
    page.click("decline all");
    assert.deepEqual(comfort(page, stores), []);
  }
  const reached = loadPage({ settings: ASKING, config: { cookies_url: settings } });
  assert.equal(reached.follow(`${settings}#settings`), true);
});

test("a site the settings page cannot reach lets the visitor decline both categories, also where the popup asks about neither", () => {
  const settings = "https://html.example.test/cookies.html";
  const level = { before: "anonymous", after: "anonymous" };
  const consent = { ...ASKING.consent, ask: [] };
  const page = loadPage({ config: { popup: false, cookies_url: settings, domain: "other.test", statistics: level, consent } });
  assert.equal(page.follow(`${settings}#settings`), false);
  assert.deepEqual(page.inputs().map(({ name }) => name), ["statistics", "preferences"]);
  page.click("decline all");
  assert.match(page.jar.get("consent"), /~statistics=0~preferences=0~/);
});

test("the native entry links the cookie settings where the settings page cannot reach the site", () => {
  const settings = "https://html.example.test/cookies.html";
  for (const [domain, links] of [["example.test", []], ["other.test", [`${settings}#settings`]]]) {
    const page = loadPage({ config: { selector: "footer", cookies_url: settings, domain } });
    assert.deepEqual(page.place.children.map(({ href }) => href), links);
  }
});

test("allowing all and declining all are offered alike", () => {
  const page = loadPage({ settings: ASKING });
  const [decline, allow] = ["decline all", "allow all"].map((label) =>
    page.dialog().all().find((element) => element.textContent === label),
  );
  assert.equal(decline.parent, allow.parent);
  assert.equal(decline.tag, allow.tag);
  assert.deepEqual(decline.style, allow.style);
});

test("a visitor allows one category of the window and leaves the other one declined", () => {
  for (const [picked, logged] of [
    [["preferences"], "statistics:declined,preferences:granted"],
    [["statistics"], "statistics:granted,preferences:declined"],
    [[], "statistics:declined,preferences:declined"],
  ]) {
    const page = loadPage({ settings: ASKING });
    assert.deepEqual(page.inputs().filter((element) => element.checked), []);
    page.inputs().filter((element) => picked.includes(element.name)).forEach((element) => {
      element.checked = true;
      element.listeners.change();
    });
    page.click("save");
    assert.deepEqual(page.logged, [logged]);
    assert.equal(page.dialog(), null);
  }
});

test("without the window no comfort setting is kept until the visitor allows it on the settings page", () => {
  const config = { popup: false };
  const { cookies, stores } = held();
  const page = loadPage({ settings: ASKING, config, cookies, stores });
  assert.equal(page.dialog(), null);
  assert.deepEqual(comfort(page, stores), []);
  const choosing = loadPage({ settings: ASKING, config, cookies: Object.fromEntries(page.jar), choosing: true });
  choosing.pick("preferences", "1");
  choosing.click("save");
  const again = held();
  const later = loadPage({
    settings: ASKING,
    config,
    cookies: { ...again.cookies, ...Object.fromEntries(choosing.jar) },
    stores: again.stores,
  });
  assert.equal(comfort(later, again.stores).length, 3);
});

test("the settings page shows the answer to both categories and changes one without the other", () => {
  const page = loadPage({ settings: ASKING, choosing: true, cookies: { consent: "id-0~statistics=0~seen=1~preferences=1" } });
  const shown = page.inputs().filter((element) => element.checked);
  assert.deepEqual(shown.map((element) => [element.name, element.value]), [["statistics", "0"], ["preferences", "1"]]);
  shown[1].checked = false;
  page.pick("preferences", "0");
  page.click("save");
  assert.deepEqual(page.logged, ["statistics:declined,preferences:declined"]);
});

test("a withdrawal on the settings page deletes the comfort settings at once", () => {
  const { cookies, stores } = held();
  const consent = "id-0~statistics=1~seen=1~preferences=1";
  const page = loadPage({ settings: ASKING, choosing: true, cookies: { ...cookies, consent }, stores });
  assert.equal(comfort(page, stores).length, 3);
  page.inputs().forEach((element) => (element.checked = false));
  page.pick("preferences", "0");
  page.click("save");
  assert.deepEqual(comfort(page, stores), []);
  assert.deepEqual(page.logged, ["statistics:granted,preferences:declined"]);
});

test("a category left open on the settings page is asked about on the next site", () => {
  const settings = loadPage({ settings: ASKING, choosing: true });
  settings.pick("statistics", "1");
  settings.click("save");
  const page = loadPage({ settings: ASKING, cookies: Object.fromEntries(settings.jar) });
  assert.doesNotThrow(() => page.click("decline comfort"));
  assert.deepEqual(page.logged, ["statistics:granted,preferences:declined"]);
});

test("a site without Matomo asks about both categories and is not reloaded by the answer", async () => {
  const config = { measured: false, statistics: { before: "none", after: "none" } };
  for (const label of ["decline all", "allow all"]) {
    const page = loadPage({ settings: ASKING, config });
    page.click(label);
    await settled();
    assert.equal(page.reloads, 0);
  }
});

test("an instance whose applications keep nothing to decide about only informs", () => {
  const nothing = { cookie: [], local_storage: [], session_storage: [] };
  const page = loadPage({ settings: ASKING, config: { consent: { ask: [], remove: nothing, keep: nothing } } });
  page.click("ok");
  assert.deepEqual(page.logged, ["informed"]);
});

test("a framed page keeps no comfort setting before the answer either", () => {
  const { cookies, stores } = held();
  const page = loadPage({ settings: ASKING, cookies, stores, framed: true });
  assert.equal(page.dialog(), null);
  assert.deepEqual(comfort(page, stores), []);
});

test("an answer given where the settings are older than the script leaves the comfort settings open for the next site", () => {
  const { cookies, stores } = held();
  const older = loadPage({ settings: OLDER, cookies, stores });
  older.click("allow");
  assert.equal(comfort(older, stores).length, 3);
  const page = loadPage({ settings: ASKING, cookies: Object.fromEntries(older.jar), stores });
  assert.deepEqual(comfort(page, stores), []);
  assert.doesNotThrow(() => page.click("allow comfort"));
});

test("the native entry links only the pages that have an address", () => {
  const page = loadPage({ config: { selector: "footer", imprint_url: "https://html.example.test/imprint.html" } });
  assert.deepEqual(
    page.place.children.map((link) => [link.textContent, link.href]),
    [["imprint", "https://html.example.test/imprint.html"]],
  );
});
