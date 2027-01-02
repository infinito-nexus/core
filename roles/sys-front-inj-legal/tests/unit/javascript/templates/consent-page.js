const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const DAY = 86400;
const YEAR = 365 * DAY;
const NOW = Date.UTC(2027, 5, 15, 22, 30);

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
const VISIT = { settings: CONFIG, config: {}, cookies: {}, stores: { localStorage: {}, sessionStorage: {} }, language: "en-GB", framed: false, drawn: true, choosing: false, held: null, answer: Promise.resolve() };
const DIALOG_TOP = 300;
const WINDOW_HEIGHT = 720;

class Element {
  constructor(tag) {
    this.tag = tag;
    this.style = {};
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.offsetHeight = 100;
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

  getBoundingClientRect() {
    return { top: DIALOG_TOP };
  }
}

/**
 * @param {object} held the keys of one storage area
 * @returns {object} the same keys behind the interface of the browser
 */
function storageArea(held) {
  return Object.defineProperty(held, "removeItem", { value: (key) => delete held[key], configurable: true });
}

class Clock extends Date {
  constructor(...given) {
    super(...(given.length ? given : [NOW]));
  }

  static now() {
    return NOW;
  }
}

/**
 * @param {number} days how long ago, negative for a day to come
 * @returns {string} that day in the form the consent cookie holds it
 */
function dayAgo(days) {
  return new Date(NOW - days * 86400000).toISOString().slice(0, 10);
}

/**
 * @param {object} options settings of the site, single overrides of them, cookies the browser holds, its two storage areas or the error it answers them with, preferred language, whether the page is framed, whether its footer is drawn before the script runs, whether it is the page with the cookie settings, choice the proxy of the sign-out page hands over, answer of the consent log, whether the browser tells no page about changed cookies
 * @returns {object} the page after the script ran: its cookies, logged choices, reload count, pending timers and elements
 */
function loadPage(options) {
  const { settings, config, cookies, stores, language, framed, drawn, choosing, held, answer, silent } = { ...VISIT, ...options };
  const script = fs
    .readFileSync(TEMPLATE, "utf8")
    .replace(/\{%-[\s\S]*?-%\}/g, "")
    .replace("{{ LEGAL_CONSENT_MAX_AGE }}", String(YEAR))
    .replace(/\{\{.*?\}\}/g, JSON.stringify(LABELS));
  const jar = new Map(Object.entries(cookies));
  const body = new Element("body");
  const place = new Element("footer");
  if (choosing) body.appendChild(Object.assign(new Element("div"), { id: SETTINGS }));
  const page = { jar, body, place: drawn ? place : null, logged: [], reloads: 0, timers: [], observers: [], sizes: [], changes: [], lifetime: null };
  const clicked = [];
  const root = { style: {}, scrollHeight: WINDOW_HEIGHT, getAttribute: (name) => (name === "data-infinito-consent" ? held : null) };
  page.root = root;
  const document = {
    body,
    documentElement: root,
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
        page.lifetime = Number(rest.find((part) => part.startsWith("max-age=")).slice(8));
      }
    },
  };
  const leaving = [];
  const window = {
    crypto: { randomUUID: () => "id-1" },
    cookieStore: {
      addEventListener: (name, run) => page.changes.push(run),
      removeEventListener: (name, run) => (page.changes = page.changes.filter((other) => other !== run)),
    },
    innerHeight: WINDOW_HEIGHT,
    scrollY: 0,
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
  if (silent) delete window.cookieStore;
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
  class ResizeObserver {
    constructor(run) {
      this.run = run;
    }

    observe() {
      page.sizes.push(this.run);
      this.run();
    }

    disconnect() {}
  }
  vm.runInNewContext(script, { document, window, location, MutationObserver, ResizeObserver, URL, Date: Clock, navigator: { languages: [language] } });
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
  page.resizeDialog = (height) => {
    page.dialog().offsetHeight = height;
    page.sizes.forEach((run) => run());
  };
  page.tell = (name, value) => page.changes.forEach((run) => run({ changed: [{ name, value }] }));
  page.changeCookie = (name, value) => {
    jar.set(name, value);
    page.tell(name, value);
  };
  page.answerElsewhere = (value) => page.changeCookie("consent", value);
  page.clearCookies = (back) => {
    jar.clear();
    if (back) jar.set("consent", back);
  };
  page.signOutASite = (back) => {
    page.clearCookies(back);
    page.observers.forEach((run) => run());
  };
  page.reopen = () => window.infinitoConsent.open();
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

module.exports = { ASKING, CONFIG, DAY, DIALOG_TOP, LABELS, OLDER, WINDOW_HEIGHT, YEAR, dayAgo, loadPage };
