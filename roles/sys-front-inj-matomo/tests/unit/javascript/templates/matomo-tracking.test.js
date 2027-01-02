// covers: roles/sys-front-inj-matomo/templates/matomo-tracking.js.j2

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const TEMPLATE = path.join(__dirname, "..", "..", "..", "..", "templates", "matomo-tracking.js.j2");
const NOW = Date.UTC(2027, 5, 15, 22, 30);
const VALUES = {
  LEGAL_CONSENT_COOKIE: "consent",
  LEGAL_CONSENT_MAX_AGE: "31536000",
  matomo_tracking_before_consent: "anonymous",
  matomo_tracking_after_consent: "full",
  matomo_site_domain: "example.test",
};

class Clock extends Date {
  static now() {
    return NOW;
  }
}

/**
 * @param {string} cookie the cookies the page may read
 * @param {?string} held the choice the proxy hands to the sign-out page, null on every other page
 * @returns {string} the level the page is measured at
 */
function level(cookie, held) {
  const script = fs
    .readFileSync(TEMPLATE, "utf8")
    .replace(/\{% if lookup[\s\S]*?\{% endif %\}/g, "")
    .replace(/\{%.*?%\}/g, "")
    .replace(/\{\{ (.*?) \}\}/g, (whole, name) => VALUES[name] || "https://matomo.example.test/");
  const window = {};
  const tag = { parentNode: { insertBefore() {} } };
  const document = {
    cookie,
    currentScript: { getAttribute: () => "1" },
    documentElement: { getAttribute: () => held },
    createElement: () => ({}),
    getElementsByTagName: () => [tag],
  };
  vm.runInNewContext(script, { document, window, Date: Clock });
  if (!window._paq) return "none";
  return window._paq.some(([command]) => command === "disableCookies") ? "anonymous" : "full";
}

test("the cookie of the visitor decides what a page measures", () => {
  assert.equal(level("", null), "anonymous");
  assert.equal(level("a=1; consent=id~statistics=0", null), "none");
  assert.equal(level("a=1; consent=id~statistics=1", null), "full");
});

test("an answer counts for a year from its day, and one with a day to come or a broken day never", () => {
  const ago = (days) => new Date(NOW - days * 86400000).toISOString().slice(0, 10);
  for (const [day, counts] of [[ago(0), true], [ago(365), true], [ago(366), false], [ago(-1), false], ["2027-02-30", false], ["soon", false], ["", false]]) {
    for (const [statistics, answered] of [["1", "full"], ["0", "none"]]) {
      const choice = `id~statistics=${statistics}~seen=1~day=${day}`;
      const wanted = counts ? answered : "anonymous";
      assert.equal(level(`a=1; consent=${choice}`, null), wanted, choice);
      assert.equal(level("", choice), wanted, `handed ${choice}`);
    }
  }
});

test("the sign-out page, whose own answer cleared the cookie, measures by the choice it was handed", () => {
  assert.equal(level("", "id~statistics=0~seen=1"), "none");
  assert.equal(level("a=1", "id~statistics=1~seen=1"), "full");
  assert.equal(level("", ""), "anonymous");
  assert.equal(level("consent=id~statistics=0", "id~statistics=1"), "none");
});
