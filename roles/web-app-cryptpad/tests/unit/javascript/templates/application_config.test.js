const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const TEMPLATE = fs.readFileSync(
  path.join(PROJECT_ROOT, "roles/web-app-cryptpad/templates/application_config.js.j2"),
  "utf8"
);
const VALUES = {
  CRYPTPAD_LEGAL_LINKS: {
    imprint: "https://legal.example.test/imprint.html",
    privacy: "https://legal.example.test/privacy.html#pad.example.test",
  },
  CRYPTPAD_LOGOUT_URL: "https://pad.example.test/end",
  CRYPTPAD_SOURCE_URL: "https://code.example.test/role",
};
const SOURCE = TEMPLATE.replace(/^\{%.*%\}\n/gm, "").replace(/\{\{ (\w+) \| to_json \}\}/g, (_match, name) =>
  JSON.stringify(VALUES[name])
);

/**
 * Args:
 *   surroundings: what the tested code finds in the browser beside the address of the sandbox and its requests.
 *
 * Returns:
 *   The settings CryptPad gets, and the kind of request its pages use afterwards.
 */
function load(surroundings) {
  class XMLHttpRequest {
    withCredentials = false;
    open(...parameters) {
      this.opened = parameters;
    }
  }
  const loaded = { XMLHttpRequest };
  vm.runInNewContext(SOURCE, {
    URL,
    XMLHttpRequest,
    addEventListener: (event, listen) => {
      loaded[event] = listen;
    },
    location: new URL("https://sandbox.pad.example.test/drive/inner.html"),
    define: (_names, factory) => {
      loaded.settings = factory({});
    },
    ...surroundings,
  });
  return loaded;
}

/**
 * Args:
 *   login: CryptPad login in the browser, null when nobody is logged in.
 *   message: what the frame with the document told the tab before.
 *   done: what CryptPad hands over, a callback or nothing.
 *
 * Returns:
 *   What happened, in its order: the cache was emptied, the tab went to an address, CryptPad went on.
 */
function signOut({ login, message, done }) {
  const steps = [];
  const location = {
    set href(address) {
      steps.push(`tab goes to ${address}`);
    },
  };
  const tab = load({
    require: (_names, use) =>
      use({
        clear: (next) => {
          steps.push("cache emptied");
          next();
        },
      }),
    window: { location },
    localStorage: { getItem: (name) => (name === "Block_hash" ? login : null) },
  });
  tab.message({ data: message });
  tab.settings.customizeLogout(done && (() => steps.push("CryptPad goes on")));
  return steps;
}

/**
 * Args:
 *   isLoggedIn: whether the browser holds a CryptPad login.
 *   address: address of the page the person opens.
 *
 * Returns:
 *   What the person gets: the page, or the login with the address it leads back to. The link leaves the address bar
 *   before the question, as in CryptPad.
 */
function openPage({ isLoggedIn, address }) {
  const steps = [];
  const location = Object.assign(new URL(address), { replace: (target) => steps.push(target) });
  const { settings } = load({
    location,
    require: (_names, use) =>
      use({
        hashToHref: (_hash, type) => type,
        getNewPadURL: (page, { href: back }) => `${page}, then ${back}`,
      }),
    window: { location },
  });
  location.hash = "";
  settings.beforeLogin(isLoggedIn, () => steps.push("page opens"));
  return steps;
}

test("a person without a CryptPad login logs in first and comes back to the own document or the new one", () => {
  for (const page of ["code/#/3/code/edit/the-id-of-the-document/", "sheet/", "drive/", "drive/#"]) {
    const address = `https://pad.example.test/${page}`;
    assert.deepEqual(openPage({ isLoggedIn: false, address }), [`login, then ${address}`]);
    assert.deepEqual(openPage({ isLoggedIn: true, address }), ["page opens"]);
  }
});

test("a shared link opens without a CryptPad login", () => {
  for (const hash of ["#/2/code/edit/the-key-of-the-document/", "#/1/view/an-older-link/"]) {
    const address = `https://pad.example.test/code/${hash}`;
    assert.deepEqual(openPage({ isLoggedIn: false, address }), ["page opens"]);
  }
});

test("the start page of CryptPad gets the legal pages of the platform and keeps its other links", () => {
  const { imprint, privacy, source } = load({}).settings;
  assert.deepEqual({ imprint, privacy }, VALUES.CRYPTPAD_LEGAL_LINKS);
  assert.equal(source, VALUES.CRYPTPAD_SOURCE_URL);
});

const query = (q, content) => JSON.stringify({ txid: "1", content, q });

test("a person who signs out leaves the platform as well", () => {
  for (const q of ["Q_LOGOUT", "Q_LOGOUT_EVERYWHERE"]) {
    assert.deepEqual(signOut({ login: "login", message: query(q, null), done: true }), [
      "cache emptied",
      `tab goes to ${VALUES.CRYPTPAD_LOGOUT_URL}`,
    ]);
  }
});

test("a person without a CryptPad login who clicks on the log-in button stays on the platform", () => {
  assert.deepEqual(signOut({ login: null, message: query("Q_LOGOUT", null), done: true }), [
    "cache emptied",
    "CryptPad goes on",
  ]);
});

test("another open tab follows the sign-out without a second visit to the sign-out page", () => {
  assert.deepEqual(signOut({ login: "login", message: query("EV_NOTIFY", null), done: undefined }), ["cache emptied"]);
});

test("a session of CryptPad that ended by itself lets CryptPad ask for its password again", () => {
  const written = query("Q_SAVE", query("Q_LOGOUT", null));
  for (const message of [{ q: "EV_NOTIFY" }, written]) {
    assert.deepEqual(signOut({ login: "login", message, done: true }), ["cache emptied", "CryptPad goes on"]);
  }
});

test("a request for a stored file carries the gate's cookie, every other request stays as it was", () => {
  const { XMLHttpRequest } = load({});
  const send = (...parameters) => {
    const request = new XMLHttpRequest();
    request.open(...parameters);
    return [request.opened, request.withCredentials];
  };
  const file = "https://pad.example.test/blob/ab/abcdef";
  const table = "blob:https://sandbox.pad.example.test/6d1f";
  assert.deepEqual(send("GET", file, true), [["GET", file, true], true]);
  assert.deepEqual(send("GET", "/common/blob/"), [["GET", "/common/blob/"], false]);
  assert.deepEqual(send("GET", table), [["GET", table], false]);
});
