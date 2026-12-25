const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ROLE = path.resolve(__dirname, "../../../..");
const LOGOUT_URL = "https://auth.example.com/logout";
const SCRIPT = fs
  .readFileSync(path.join(ROLE, "templates/javascript.js.j2"), "utf8")
  .replace(/{% .+? %}/g, "")
  .replace(/{{ (.+?) }}/g, JSON.stringify(LOGOUT_URL));

function element(tagName) {
  return {
    tagName,
    children: [],
    attributes: {},
    setAttribute(name, value) {
      this.attributes[name] = value;
    },
    appendChild(child) {
      this.children.push(child);
      return child;
    },
  };
}

function linksIn({ children }) {
  return children.flatMap((child) => ["data-injected-logout" in child.attributes ? [child] : [], linksIn(child)].flat());
}

function open(parts) {
  const page = Object.fromEntries(parts.map((selector) => [selector, element(selector)]));
  let onChange;
  const document = {
    documentElement: {},
    createElement: element,
    querySelector: (selector) =>
      selector === "[data-injected-logout]"
        ? Object.values(page).flatMap(linksIn)[0] || null
        : page[selector] || null,
  };
  const window = {};
  vm.runInNewContext(
    SCRIPT,
    {
      window,
      document,
      MutationObserver: class {
        constructor(callback) {
          onChange = callback;
        }

        observe() {}
      },
    },
    { contextCodeGeneration: { strings: false } },
  );
  onChange();
  const links = Object.fromEntries(
    parts.map((selector) => [selector, linksIn(page[selector]).map(({ href }) => href)]),
  );
  return { window, links };
}

const MENU = ".dropdown-profile-pic .dropdown-menu";

test("a wide screen gets one sign-out entry in the account menu", () => {
  assert.deepEqual(open(["header", MENU]).links, { header: [], [MENU]: [LOGOUT_URL] });
});

test("a phone has no account menu and gets the entry in the header", () => {
  assert.deepEqual(open(["header", ".bottom-nav"]).links, { header: [LOGOUT_URL], ".bottom-nav": [] });
});

test("a page nobody is signed in to gets none", () => {
  assert.deepEqual(open(["header"]).links, { header: [] });
});

test("the bundle finds the window without evaluating code, and nothing else is evaluated", () => {
  const { window } = open(["header"]);
  assert.equal(new window.Function("return this")(), window);
  assert.equal(window.Function("return this")(), window);
  assert.throws(() => new window.Function("return 1"), { name: "EvalError" });
  assert.throws(() => window.Function("a", "return this"), { name: "EvalError" });
});
