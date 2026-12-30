// covers: roles/web-app-dashboard/tests/e2e/playwright/test-icons.js group_vars/all/00_general.yml
// covers: tests/unit/javascript/utils/internals.js
// covers: tests/unit/javascript/utils/domain.js
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const { DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));

const { isSimpleIcon } = loadInternals(
  path.join(PROJECT_ROOT, "roles/web-app-dashboard/tests/e2e/playwright/test-icons.js"),
  ["isSimpleIcon"],
  {},
  {},
);

test("a logo port-ui inlined after its probe failed and its download succeeded is a Simple Icons logo", () => {
  assert.equal(isSimpleIcon({ tag: "svg", src: null }), true);
});

test("a logo the browser loads from the public icon domain is a Simple Icons logo", () => {
  assert.equal(isSimpleIcon({ tag: "img", src: `https://icon.${DOMAIN}/keycloak.svg` }), true);
  assert.equal(isSimpleIcon({ tag: "img", src: "http://icon.abcdefghijklmnop.onion/keycloak.svg" }), true);
});

test("an image from any other address is no Simple Icons logo", () => {
  assert.equal(isSimpleIcon({ tag: "img", src: "http://172.17.0.1:8044/keycloak.svg" }), false);
  assert.equal(isSimpleIcon({ tag: "img", src: `https://file.${DOMAIN}/assets/img/logo.svg` }), false);
  assert.equal(isSimpleIcon({ tag: "img", src: "/static/cache/keycloak.svg" }), false);
});

test("the Font Awesome fallback of a card is no Simple Icons logo", () => {
  assert.equal(isSimpleIcon({ tag: "i", src: null }), false);
});
