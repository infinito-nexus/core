// covers: roles/sys-front-inj-legal/templates/consent.js.j2

const test = require("node:test");
const assert = require("node:assert/strict");

const { ASKING, DAY, YEAR, dayAgo, loadPage } = require("./consent-page.js");

const ANSWER = "id-7~statistics=1~preferences=1~seen=1";

/**
 * @param {string} value the consent cookie
 * @returns {?string} the day it holds
 */
function dayOf(value) {
  const found = value.match(/~day=([^~]*)/);
  return found && found[1];
}

/**
 * @param {string} consent the consent cookie the browser holds
 * @returns {object} the page with it and with a comfort setting of an application
 */
function visit(consent) {
  return loadPage({ settings: ASKING, cookies: { consent, language: "de" } });
}

test("an answer holds the day it was given and nothing finer", () => {
  const page = loadPage();
  page.click("allow");
  assert.equal(page.jar.get("consent"), `id-1~statistics=1~seen=1~day=${dayAgo(0)}`);
  assert.equal(page.lifetime, YEAR);
});

test("an answer one day too old asks again and allows nothing, one day younger counts", () => {
  for (const [days, counts] of [[365, true], [366, false]]) {
    const page = visit(`${ANSWER}~day=${dayAgo(days)}`);
    assert.equal(page.dialog() === null, counts, `${days} days`);
    assert.equal(page.jar.has("language"), counts, `${days} days`);
  }
});

test("a day to come or one nobody can read counts as no answer", () => {
  for (const day of [dayAgo(-1), "", "soon", "2027", "2027-02-30", "2027-13-01"]) {
    const page = visit(`${ANSWER}~day=${day}`);
    assert.notEqual(page.dialog(), null, day);
    assert.equal(page.jar.has("language"), false, day);
  }
});

test("an answer without a day stays and gets the day of the first visit", () => {
  const page = visit(ANSWER);
  assert.equal(page.dialog(), null);
  assert.equal(page.jar.get("consent"), `${ANSWER}~day=${dayAgo(0)}`);
});

test("a new answer begins a new year, the notice on AI systems does not", () => {
  const config = { ai_url: "https://html.example.test/ai.html" };
  const page = loadPage({ config, cookies: { consent: `id-7~statistics=0~seen=1~day=${dayAgo(300)}` } });
  page.notice().querySelector("button").listeners.click();
  assert.match(page.jar.get("consent"), /~ai=1/);
  assert.equal(dayOf(page.jar.get("consent")), dayAgo(300));
  assert.equal(page.lifetime, 66 * DAY);
  page.reopen();
  page.click("allow");
  assert.equal(dayOf(page.jar.get("consent")), dayAgo(0));
});

test("a sign-out shortly before the year ends does not prolong the answer", () => {
  const held = `${ANSWER}~day=${dayAgo(360)}`;
  for (const back of ["", held]) {
    const page = loadPage({ held });
    page.signOutASite(back);
    assert.equal(page.jar.get("consent"), held);
    assert.equal(page.lifetime, 6 * DAY);
  }
});

test("the sign-out page hands no answer back whose year has ended, and asks", () => {
  const held = `${ANSWER}~day=${dayAgo(366)}`;
  const page = loadPage({ held });
  page.signOutASite("");
  assert.equal(page.jar.has("consent"), false);
  assert.notEqual(page.dialog(), null);
});

test("the cookie counts the answers of one day from the second on, and a new day begins anew", () => {
  const page = visit(ANSWER);
  for (const [label, grant, count] of [["decline all", 0, 2], ["allow all", 1, 3]]) {
    page.reopen();
    page.click(label);
    assert.equal(page.jar.get("consent"), `id-7~statistics=${grant}~preferences=${grant}~seen=1~day=${dayAgo(0)}~count=${count}`);
  }
  const later = visit(`${ANSWER}~day=${dayAgo(1)}~count=3`);
  later.reopen();
  later.click("allow all");
  assert.equal(later.jar.get("consent"), `${ANSWER}~day=${dayAgo(0)}`);
});

test("an answer to one category does not prolong the older one to the other category", () => {
  const page = visit(`id-7~statistics=1~seen=1~day=${dayAgo(360)}`);
  page.click("decline comfort");
  assert.equal(page.jar.get("consent"), `id-7~statistics=1~preferences=0~seen=1~day=${dayAgo(360)}~count=2`);
  assert.equal(page.lifetime, 6 * DAY);
  page.reopen();
  page.click("allow all");
  assert.equal(dayOf(page.jar.get("consent")), dayAgo(0));
});

test("a value nobody writes is read as the proxy and the tracker read it", () => {
  for (const [end, counts] of [[`~day=${dayAgo(1)}~day=soon`, true], [`~day=soon~day=${dayAgo(1)}`, false], [`~day=${dayAgo(1)}=x`, false], ["~day", true]]) {
    assert.equal(visit(`${ANSWER}${end}`).dialog() === null, counts, end);
  }
  const page = visit(`${ANSWER}~`);
  page.reopen();
  page.click("allow all");
  assert.equal(page.jar.get("consent"), `${ANSWER}~day=${dayAgo(0)}~count=2`);
});
