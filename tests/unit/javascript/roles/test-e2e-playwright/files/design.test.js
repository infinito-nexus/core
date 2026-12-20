const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const { UNPARSEABLE_COLOUR, browserGlobals, styledElement } = require(
  path.join(PROJECT_ROOT, "tests/unit/javascript/utils/canvas.js"),
);
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const globals = {};
const { measure } = loadInternals(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/design.js"),
  ["measure"],
  {},
  globals,
);
const page = { evaluate: async (callback, argument) => callback(argument) };

const freezeGlobals = {};
const { freezeTransitions, FREEZE_CSS } = loadInternals(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/design.js"),
  ["freezeTransitions", "FREEZE_CSS"],
  { "@playwright/test": { expect: (value, message) => ({ toBe: (expected) => assert.equal(value, expected, message) }) } },
  freezeGlobals,
);

function documentWithStyleSrc(allowed) {
  const head = [];
  head.append = (element) => {
    element.sheet = allowed ? { cssRules: [element.textContent] } : null;
    head.push(element);
  };
  return { head, createElement: (tag) => ({ tag, textContent: "", sheet: null }) };
}

const cspNoisyPage = {
  evaluate: async (callback, argument) => callback(argument),
  addStyleTag: async () => {
    throw new Error("Connecting to 'https://api.iconify.design/bi.json?icons=plus' violates the following Content Security Policy directive");
  },
};

function sample(css, parentCss) {
  const parent = parentCss ? styledElement(parentCss, null) : null;
  Object.assign(globals, browserGlobals({}, { "#target": styledElement(css, parent) }));
  return measure(page, "#target").then(structuredClone);
}

test("measure reads the text colour against the first opaque background up the tree", async () => {
  assert.deepEqual(
    await sample({ color: "rgb(10, 20, 30)", "background-color": "rgba(0, 0, 0, 0)" }, { "background-color": "#ffffff" }),
    { background: [255, 255, 255], color: [10, 20, 30] },
  );
});

test("measure samples a colour canvas cannot parse as black, not as the background sampled before it", async () => {
  assert.deepEqual(await sample({ color: UNPARSEABLE_COLOUR, "background-color": "rgb(255, 255, 255)" }), {
    background: [255, 255, 255],
    color: [0, 0, 0],
  });
});

test("freezeTransitions applies the freeze while the page logs an unrelated CSP violation", async () => {
  freezeGlobals.document = documentWithStyleSrc(true);
  await freezeTransitions(cspNoisyPage);
  assert.deepEqual(
    freezeGlobals.document.head.map((element) => [element.tag, element.textContent]),
    [["style", FREEZE_CSS]],
  );
});

test("freezeTransitions fails when the page's style-src blocks the freeze", async () => {
  freezeGlobals.document = documentWithStyleSrc(false);
  await assert.rejects(freezeTransitions(cspNoisyPage), /blocked by the page's style-src/);
});
