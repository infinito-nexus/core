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

const BLOCKED_FETCH =
  "Connecting to 'https://api.iconify.design/bi.json?icons=plus' violates the following Content Security Policy directive: \"connect-src 'self'\". The action has been blocked.";

function expect(actual, message) {
  return {
    toBe: (expected) => assert.equal(actual, expected, message),
    toBeGreaterThan: (limit) => assert.ok(actual > limit, message),
    toBeGreaterThanOrEqual: (limit) => assert.ok(actual >= limit, message),
    toBeLessThan: (limit) => assert.ok(actual < limit, message),
  };
}
expect.poll = (read, { message }) => ({ not: { toBeNull: async () => assert.notEqual(await read(), null, message) } });

const shellGlobals = {};
const shell = loadInternals(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/design.js"),
  ["assertLightAndDark", "assertReadable"],
  { "@playwright/test": { expect } },
  shellGlobals,
);

/**
 * Args:
 *   backgrounds: computed background per color scheme of the element `#shell` resolves to.
 *
 * Returns:
 *   A page double whose `addStyleTag` fails like Playwright's does while the page logs a blocked fetch, and the sheets its document adopted.
 */
function pageLoggingBlockedFetches(backgrounds) {
  const element = styledElement({ color: "rgb(0, 0, 0)", "background-color": backgrounds.light }, null);
  const adopted = [];
  Object.assign(shellGlobals, browserGlobals({}, { "#shell": element }), {
    CSSStyleSheet: class {
      replaceSync(text) {
        this.text = text;
      }
    },
    requestAnimationFrame: (callback) => callback(),
  });
  Object.defineProperty(shellGlobals.document, "adoptedStyleSheets", {
    get: () => adopted,
    set: (sheets) => adopted.splice(0, adopted.length, ...sheets),
  });
  const page = {
    addStyleTag: async () => {
      throw new Error(BLOCKED_FETCH);
    },
    emulateMedia: async ({ colorScheme }) => {
      element.css["background-color"] = backgrounds[colorScheme ?? "light"];
    },
    evaluate: async (callback, argument) => callback(argument),
    waitForFunction: async () => undefined,
  };
  return { adopted, page };
}

const FROZEN = ["*, *::before, *::after { transition: none !important; }"];

test("assertLightAndDark freezes transitions on a page whose own fetches its CSP blocks", async () => {
  const { adopted, page } = pageLoggingBlockedFetches({ light: "rgb(255, 255, 255)", dark: "rgb(0, 0, 0)" });
  await shell.assertLightAndDark(page, "#shell", "shell");
  assert.deepEqual(
    adopted.map((sheet) => sheet.text),
    FROZEN,
  );
});

test("assertReadable freezes transitions on a page whose own fetches its CSP blocks", async () => {
  const { adopted, page } = pageLoggingBlockedFetches({ light: "rgb(255, 255, 255)", dark: "rgb(255, 255, 255)" });
  await shell.assertReadable(page, ["#shell"], "shell");
  assert.deepEqual(
    adopted.map((sheet) => sheet.text),
    FROZEN,
  );
});
