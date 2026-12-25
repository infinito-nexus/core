const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-chess/tests/e2e/playwright/test-design.js");
const COSMOS_SKY = path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/cosmos-sky.js");
const LEGIBLE = "data-cosmos-legible";
const NOTE_TEST = "design: a move note frames the King's reply and its pager";

const chain = new Proxy(function () {}, {
  get: (_target, name) => (name === "then" ? undefined : chain),
  apply: () => chain,
});

function permissive(own) {
  return new Proxy(own, {
    get: (target, name) => (name in target ? target[name] : name === "then" ? undefined : chain),
  });
}

function loadNoteTest(band) {
  const attributes = new Map([[LEGIBLE, band]]);
  const document = {
    documentElement: {
      getAttribute: (name) => attributes.get(name) ?? null,
      setAttribute: (name, value) => attributes.set(name, String(value)),
    },
  };
  class MutationObserver {
    observe() {}
    disconnect() {}
  }
  const assertions = [];
  const design = permissive({
    assertToken: async (_page, selector, _property, token) => {
      assertions.push({ selector, token, band: attributes.get(LEGIBLE) });
    },
  });
  const playwright = { test: chain, expect: chain };
  const skyGlobals = { document, MutationObserver };
  loadInternals(
    COSMOS_SKY,
    [],
    { "./design": design, "@playwright/test": playwright, "./timeouts": { resolveTimeout: (value) => value } },
    skyGlobals,
  );
  const registered = new Map();
  const specTest = Object.assign((title, body) => registered.set(title, body), { skip() {}, setTimeout() {} });
  const specGlobals = {};
  loadInternals(
    SPEC,
    [],
    {
      "@playwright/test": { test: specTest, expect: chain },
      "./design": design,
      "./cosmos-sky": skyGlobals.module.exports,
      "./personas": permissive({
        decodeDotenvQuotedValue: (value) => value,
        normalizeBaseUrl: (value) => value,
        requireDotenvValue: (value, name) => value || name,
      }),
      "./service-gating": { isServiceEnabled: () => true, skipUnlessServiceEnabled() {} },
      "./timeouts": { resolveTimeout: (value) => value },
    },
    specGlobals,
  );
  specGlobals.module.exports.register();
  const page = permissive({ evaluate: async (callback, argument) => callback(argument) });
  return { run: () => registered.get(NOTE_TEST)({ page }), assertions };
}

test("the move note test reads every --cosmos-text link with the sky band pinned to all", async () => {
  const { run, assertions } = loadNoteTest("top");
  await run();
  const onSky = assertions.filter(({ token }) => token === "--cosmos-text");
  assert.ok(
    onSky.some(({ selector }) => selector === "div.pagination p.align-left a"),
    "the pager link is asserted against --cosmos-text",
  );
  assert.deepEqual(
    onSky.filter(({ band }) => band !== "all"),
    [],
    "a twilight sky sets the band to top, where the cosmos sheet paints body children in --design-text",
  );
});
