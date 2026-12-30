const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const SOURCE = fs.readFileSync(path.join(PROJECT_ROOT, "roles/web-app-cryptpad/files/javascript/keep_link.js"), "utf8");
const ORIGIN = "https://pad.example.test";
const RETURN_PATH = "/back";
const LINK = `${ORIGIN}/code/#/2/code/edit/the-key-of-the-document/`;
const STORAGE = {
  getItem(name) {
    return Object.hasOwn(this, name) ? this[name] : null;
  },
  setItem(name, value) {
    this[name] = value;
  },
  removeItem(name) {
    delete this[name];
  },
};

function storage(entries) {
  return Object.assign(Object.create(STORAGE), entries);
}

/**
 * Returns:
 *   A browser in which somebody has used CryptPad: its local storage and the names of its databases.
 */
function usedBrowser() {
  return {
    entries: storage({
      Block_hash: "login",
      User_hash: "drive",
      CRYPTPAD_LANG: "de",
      "CRYPTPAD_STORE|colortheme": "dark",
    }),
    databases: new Set(["cp_cache", "localforage"]),
  };
}

/**
 * Args:
 *   address: address of the page the script stands in.
 *   tab: session storage of the browser tab; the script changes it.
 *   browser: what usedBrowser() returns; the script changes it.
 *
 * Returns:
 *   The absolute address the script sends the tab to.
 */
function follow(address, tab, browser) {
  const { href, pathname } = new URL(address);
  const targets = [];
  const window = {
    location: { href, pathname, replace: (target) => targets.push(new URL(target, href).href) },
    indexedDB: { deleteDatabase: (name) => browser.databases.delete(name) },
    localStorage: browser.entries,
    sessionStorage: tab,
  };
  vm.runInNewContext(SOURCE, {
    window,
    document: { currentScript: { dataset: { returnPath: RETURN_PATH } } },
    URL,
    URLSearchParams,
  });
  assert.equal(targets.length, 1);
  return targets[0];
}

test("a link survives the sign-in, and its key never reaches the address of the sign-in", () => {
  const tab = storage({});
  const signIn = follow(LINK, tab, usedBrowser());
  assert.equal(new URL(signIn).pathname, "/oauth2/start");
  assert.equal(new URL(signIn).searchParams.get("rd"), RETURN_PATH);
  assert.ok(!signIn.includes("the-key-of-the-document"));
  assert.equal(follow(`${ORIGIN}${RETURN_PATH}`, tab, usedBrowser()), LINK);
});

test("a kept link is used once", () => {
  const tab = storage({});
  follow(LINK, tab, usedBrowser());
  follow(`${ORIGIN}${RETURN_PATH}`, tab, usedBrowser());
  assert.equal(follow(`${ORIGIN}${RETURN_PATH}`, tab, usedBrowser()), `${ORIGIN}/login/`);
});

test("a person who opened the start page logs in to CryptPad next", () => {
  const tab = storage({});
  follow(`${ORIGIN}/`, tab, usedBrowser());
  assert.equal(follow(`${ORIGIN}${RETURN_PATH}`, tab, usedBrowser()), `${ORIGIN}/login/`);
});

test("the next person at the browser finds neither the CryptPad login of the one before nor pictures of documents", () => {
  const browser = usedBrowser();
  follow(LINK, storage({}), browser);
  assert.deepEqual(Object.entries(browser.entries), [
    ["CRYPTPAD_LANG", "de"],
    ["CRYPTPAD_STORE|colortheme", "dark"],
  ]);
  assert.deepEqual([...browser.databases], []);
});

test("the way back from the sign-in leaves the browser as it is", () => {
  const browser = usedBrowser();
  follow(`${ORIGIN}${RETURN_PATH}`, storage({}), browser);
  assert.deepEqual(browser, usedBrowser());
});
