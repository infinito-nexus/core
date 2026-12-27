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
const LABELS = {
  en: {
    ai_notice_text: "ai",
    consent_allow: "allow",
    consent_decline: "decline",
    consent_ok: "ok",
    legal_ai: "ai page",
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
  statistics: { before: "none", after: "full" },
};
const VISIT = { config: {}, cookies: {}, language: "en-GB", framed: false, drawn: true, answer: Promise.resolve() };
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
    const attribute = selector.match(/^\[(.+)\]$/);
    return this.all().find((child) => (attribute ? attribute[1] in child.attributes : child.tag === selector)) || null;
  }

  focus() {}
}

/**
 * @param {object} options config overrides, cookies the browser holds, preferred language, whether the page is framed, whether its footer is drawn before the script runs, answer of the consent log
 * @returns {object} the page after the script ran: its cookies, logged choices, reload count, pending timers and elements
 */
function loadPage(options) {
  const { config, cookies, language, framed, drawn, answer } = { ...VISIT, ...options };
  const script = fs
    .readFileSync(TEMPLATE, "utf8")
    .replace(/\{%-[\s\S]*?-%\}/g, "")
    .replace(/\{\{.*?\}\}/g, JSON.stringify(LABELS));
  const jar = new Map(Object.entries(cookies));
  const body = new Element("body");
  const place = new Element("footer");
  const page = { jar, body, place: drawn ? place : null, logged: [], reloads: 0, timers: [], observers: [] };
  const document = {
    body,
    readyState: "complete",
    currentScript: { getAttribute: () => JSON.stringify({ ...CONFIG, ...config }) },
    createElement: (tag) => new Element(tag),
    createTextNode: () => new Element("#text"),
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
  const window = {
    crypto: { randomUUID: () => "id-1" },
    setTimeout: (run) => page.timers.push(run),
    fetch(url) {
      page.logged.push(new URL(url, "https://app.example.test").searchParams.get("choice"));
      return answer;
    },
  };
  window.self = window;
  window.top = framed ? {} : window;
  const location = { hostname: "app.example.test", protocol: "https:", reload: () => (page.reloads += 1) };
  class MutationObserver {
    constructor(run) {
      this.run = run;
    }

    observe() {
      page.observers.push(this.run);
    }
  }
  vm.runInNewContext(script, { document, window, location, MutationObserver, navigator: { languages: [language] } });
  page.draw = () => {
    page.place = new Element("footer");
    page.observers.forEach((run) => run());
  };
  page.dialog = () => document.getElementById(DIALOG);
  page.notice = () => document.getElementById(NOTICE);
  page.click = (label) => body.all().find((element) => element.textContent === label).listeners.click();
  return page;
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
  const page = loadPage({ config: { ai_url: "https://html.example.test/ai.html" }, cookies: { [name]: value } });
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

test("the native entry links only the pages that have an address", () => {
  const page = loadPage({ config: { selector: "footer", imprint_url: "https://html.example.test/imprint.html" } });
  assert.deepEqual(
    page.place.children.map((link) => [link.textContent, link.href]),
    [["imprint", "https://html.example.test/imprint.html"]],
  );
});
