// covers: roles/web-app-presenton/templates/javascript.js.j2

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const TEMPLATE = path.join(__dirname, "..", "..", "..", "..", "templates", "javascript.js.j2");
const PAGE = "https://slides.example.test/settings";
const SIGN_OUT = "/oauth2/sign_out?rd=there";

/**
 * Returns:
 *   The browser window after the script ran behind the gate, with every request that went on to the server.
 */
function loadPage() {
  const script = fs
    .readFileSync(TEMPLATE, "utf8")
    .replace(/^\{%.*%\}$/gm, "")
    .replace(/\{\{[^}]*logout_url[^}]*\}\}/, JSON.stringify(SIGN_OUT))
    .replace(/\{\{[^}]*\}\}/g, JSON.stringify(""));
  const sent = [];
  const window = {
    location: { href: PAGE },
    fetch(...request) {
      sent.push(request);
      return "the server's answer";
    },
  };
  vm.runInNewContext(script, { document: { createElement: () => ({}), head: { append() {} } }, window, URL, Promise });
  return { window, sent };
}

test("Presenton's sign-out request becomes a visit of the gate's sign-out", () => {
  for (const address of ["/api/v1/auth/logout", new URL("/api/v1/auth/logout", PAGE), new Request(new URL("/api/v1/auth/logout", PAGE))]) {
    const { window, sent } = loadPage();
    window.fetch(address, { method: "POST" });
    assert.equal(window.location.href, SIGN_OUT);
    assert.deepEqual(sent, []);
  }
});

test("every other request reaches the server as the page wrote it", () => {
  const { window, sent } = loadPage();
  const request = ["/api/v1/auth/status?next=/api/v1/auth/logout", { method: "GET" }];
  assert.equal(window.fetch(...request), "the server's answer");
  assert.deepEqual(sent, [request]);
  assert.equal(window.location.href, PAGE);
});
