const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const { checksNativeEntry, generatedTopic, setBeforeConsent, undeclared } = require(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/legal-check.js"),
);

const DECLARED = [
  { name: "infinito_consent", kind: "cookie", category: "essential" },
  { name: "_pk_id.*", kind: "cookie", category: "statistics" },
  { name: "infinito-menu-folded", kind: "local_storage", category: "essential" },
];
const ENTRIES = [
  { topic: "imprint", url: "https://html.example.org/legal/imprint.html" },
  { topic: "privacy", url: "https://html.example.org/legal/privacy.html#chat.example.org" },
];

test("observed items a declaration or pattern of the same kind covers pass", () => {
  const observed = [
    { name: "infinito_consent", kind: "cookie" },
    { name: "_pk_id.1.abcd", kind: "cookie" },
    { name: "infinito-menu-folded", kind: "local_storage" },
  ];
  assert.deepEqual(undeclared(observed, DECLARED), []);
});

test("an undeclared item or a declared name of another kind fails, sorted", () => {
  const observed = [
    { name: "tracker", kind: "cookie" },
    { name: "infinito_consent", kind: "local_storage" },
  ];
  assert.deepEqual(undeclared(observed, DECLARED), ["cookie tracker", "local_storage infinito_consent"]);
});

test("a pattern's dots are literal", () => {
  assert.deepEqual(undeclared([{ name: "_pk_idX1", kind: "cookie" }], DECLARED), ["cookie _pk_idX1"]);
});

test("a cookie of a category that needs consent is reported before consent", () => {
  const observed = [
    { name: "infinito_consent", kind: "cookie" },
    { name: "_pk_id.1.abcd", kind: "cookie" },
  ];
  assert.deepEqual(setBeforeConsent(observed, DECLARED, ["statistics"]), ["cookie _pk_id.1.abcd (statistics)"]);
  assert.deepEqual(setBeforeConsent(observed, DECLARED, []), []);
});

test("an item also declared as essential is not a consent violation", () => {
  const declared = [...DECLARED, { name: "_pk_id.*", kind: "cookie", category: "essential" }];
  assert.deepEqual(setBeforeConsent([{ name: "_pk_id.1", kind: "cookie" }], declared, ["statistics"]), []);
});

test("only selector, redirect and setting have a native entry to check", () => {
  assert.deepEqual(
    ["selector", "redirect", "setting", "script", "none"].map(checksNativeEntry),
    [true, true, true, false, false],
  );
});

test("a link leads to a generated page by origin and path, ignoring hash and query", () => {
  assert.equal(generatedTopic("https://html.example.org/legal/privacy.html?lang=de#x", ENTRIES), "privacy");
  assert.equal(generatedTopic("https://html.example.org/legal/imprint.html", ENTRIES), "imprint");
  assert.equal(generatedTopic("https://chat.example.org/legal/imprint.html", ENTRIES), "");
  assert.equal(generatedTopic("not a url", ENTRIES), "");
});
