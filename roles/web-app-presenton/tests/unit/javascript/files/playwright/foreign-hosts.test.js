const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const Module = require("node:module");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const { DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));

const SPECS = path.join(PROJECT_ROOT, "roles/web-app-presenton/tests/e2e/playwright");
const PERSONAS = path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas");
const BASE = "http://slides.abcdefghijklmnop.onion";
const ISSUER = `https://auth.main.${DOMAIN}/realms/main`;
const SIGN_IN_PAGE = [ISSUER, `https://cdn.main.${DOMAIN}/fonts.css`, `https://matomo.main.${DOMAIN}/matomo.js`];
const TRACKER = "https://tracker.example/collect";
const SENTENCE = "The mock model answers every question with this one sentence";
const WATCHING = {
  "test-foreign-hosts.js": "administrator: no page asks a foreign host",
  "test-draft.js": "administrator: a few sentences become a presentation file that opens",
};

Object.assign(process.env, {
  PLAYWRIGHT_NETWORK_SUFFIXES: JSON.stringify({ tor: ".onion" }),
  APP_BASE_URL: BASE,
  CANONICAL_DOMAIN: "slides.abcdefghijklmnop.onion",
  DOMAIN_PRIMARY: `main.${DOMAIN}`,
  OIDC_ISSUER_URL: ISSUER,
});

const loadModule = Module._load;
Module._load = function (request, ...rest) {
  return request === "@playwright/test" ? {} : loadModule.call(this, request, ...rest);
};
const personas = require(PERSONAS);
Module._load = loadModule;

const anything = new Proxy(() => {}, {
  get: (_target, key) => (key === "then" ? undefined : anything),
  apply: () => anything,
});

/**
 * Args:
 *   file: name of a spec that watches the hosts.
 *   asked: the addresses the pages of Presenton ask besides their own.
 *
 * Returns:
 *   The run of its watching test in the onion pass, where the sign-in page asks the hosts of the clearnet platform.
 */
function watchingTest(file, asked) {
  const listeners = [];
  const ask = (address) => listeners.forEach((listener) => listener({ url: () => address }));
  const context = { on: (_event, listener) => listeners.push(listener) };
  const shown = { address: "" };
  const download = { suggestedFilename: () => "slides.pptx", path: async () => "slides.pptx" };
  const known = { context: () => context, url: () => shown.address, waitForEvent: async () => download };
  const page = new Proxy(known, { get: (target, key) => target[key] ?? anything });
  const gotoOnion = async (_page, address) => {
    shown.address = address;
    [address, ...asked].forEach(ask);
  };

  const tests = {};
  const playwrightTest = Object.assign((title, body) => (tests[title] = body), { use() {}, setTimeout() {} });
  const expect = Object.assign(
    (value, message) =>
      new Proxy({}, {
        get: (_target, matcher) => (wanted) => {
          if (matcher === "toEqual" && wanted.length === 0) assert.equal([...value].join(" "), "", message);
        },
      }),
    { arrayContaining: (values) => values },
  );
  const { watchForeignHosts } = loadInternals(
    path.join(SPECS, "_shared.js"),
    ["watchForeignHosts"],
    { "@playwright/test": { expect }, "./personas": personas },
    {},
  );
  const slide = new Map([["ppt/slides/slide1.xml", Buffer.from(SENTENCE)]]);
  loadInternals(
    path.join(SPECS, file),
    [],
    {
      "@playwright/test": { test: playwrightTest, expect },
      "node:fs": { readFileSync: () => "" },
      "./service-gating": { isServiceEnabled: () => true, skipUnlessServiceEnabled() {} },
      "./personas": { gotoOnion, attachDiagnostics() {}, async installCspViolationObserver() {}, async expectNoCspViolations() {}, assertCspResponseHeader() {} },
      "./_shared": {
        env: { appBaseUrl: BASE },
        watchForeignHosts,
        signIn: async () => SIGN_IN_PAGE.forEach(ask),
        unzip: () => slide,
        async removePresentation() {},
      },
    },
    { URL },
  );
  return () => tests[WATCHING[file]]({ page });
}

for (const file of Object.keys(WATCHING)) {
  test(`${file}: the hosts of the sign-in page are none of Presenton`, async () => {
    await watchingTest(file, [])();
  });

  test(`${file}: a foreign host that a page of Presenton asks fails the test`, async () => {
    await assert.rejects(watchingTest(file, [TRACKER])(), /tracker\.example/);
  });
}
