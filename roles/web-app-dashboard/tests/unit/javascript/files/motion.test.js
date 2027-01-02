const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SOURCE = path.join(
  __dirname,
  "..", "..", "..", "..", "..", "..",
  "roles", "web-app-dashboard", "files", "javascript", "motion.js",
);

function dashboard(lessMotion) {
  const handlers = {};
  const calm = { matches: lessMotion };
  const document = {
    addEventListener: (type, handler) => {
      handlers[type] = handler;
    },
  };
  const window = {
    matchMedia: (query) => {
      assert.equal(query, "(prefers-reduced-motion: reduce)");
      return calm;
    },
  };
  vm.runInNewContext(fs.readFileSync(SOURCE, "utf8"), { document, window });

  const light = {};
  const card = {
    getBoundingClientRect: () => ({ left: 100, top: 40 }),
    style: {
      setProperty: (name, value) => {
        light[name] = value;
      },
    },
  };
  const title = { closest: (selector) => (selector === ".portui-dashboard .card" ? card : null) };
  const move = (target) => handlers.pointermove({ target, clientX: 130, clientY: 65 });
  return { calm, light, move, title };
}

test("the light stands where the mouse is inside the card", () => {
  const { light, move, title } = dashboard(false);
  move(title);

  assert.deepEqual(light, { "--dashboard-light-x": "30px", "--dashboard-light-y": "25px" });
});

test("the light stays away for a visitor who asks for less motion, also when asked while the page is open", () => {
  const { calm, light, move, title } = dashboard(true);
  move(title);
  assert.deepEqual(light, {});

  calm.matches = false;
  move(title);
  assert.equal(light["--dashboard-light-x"], "30px");
});

test("a move outside of every card changes nothing", () => {
  const { light, move } = dashboard(false);
  move({ closest: () => null });
  move({});

  assert.deepEqual(light, {});
});
