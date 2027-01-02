// covers: roles/sys-front-inj-legal/templates/consent.js.j2

const test = require("node:test");
const assert = require("node:assert/strict");

const { ASKING, dayAgo, loadPage } = require("./consent-page.js");

const DECLINED = `id-7~statistics=0~seen=1~day=${dayAgo(1)}`;
const ALLOWED = `id-7~statistics=1~seen=1~day=${dayAgo(1)}`;
const THEN_DECLINED = `id-7~statistics=0~seen=1~day=${dayAgo(0)}`;
const THEN_ALLOWED = `id-7~statistics=1~seen=1~day=${dayAgo(0)}`;

/**
 * @param {object[]} pages the sign-out pages that share one cookie
 * @param {string} value the cookie they hear of first
 * @returns {?string} the cookie that every page leaves alone, null when they never fall quiet
 */
function settled(pages, value) {
  let shared = value;
  for (let turn = 0; turn < 10; turn += 1) {
    const before = shared;
    for (const page of pages) {
      page.answerElsewhere(shared);
      if (page.jar.get("consent") !== shared) {
        shared = page.jar.get("consent");
        break;
      }
    }
    if (shared === before) return shared;
  }
  return null;
}

test("a sign-out page whose own answer cleared the choice takes over the one it was handed and does not ask", () => {
  const page = loadPage({ held: DECLINED });
  assert.equal(page.jar.get("consent"), DECLINED);
  assert.equal(page.dialog(), null);
  assert.deepEqual(page.logged, []);
});

test("a newer choice the browser holds wins over the handed one", () => {
  const current = THEN_ALLOWED;
  const page = loadPage({ held: DECLINED, cookies: { consent: current } });
  assert.equal(page.jar.get("consent"), current);
});

test("the sign-out page puts the choice back after every site that cleared it", () => {
  const page = loadPage({ held: DECLINED });
  for (const site of ["one", "two"]) {
    page.signOutASite();
    assert.equal(page.jar.get("consent"), DECLINED, site);
  }
  assert.equal(page.dialog(), null);
});

test("an answer given on the sign-out page outlives the sites that clear the cookies after it", () => {
  for (const held of ["", "id-7~ai=1"]) {
    const page = loadPage({ held });
    page.click("decline");
    const answered = page.jar.get("consent");
    assert.notEqual(answered, held);
    for (const back of ["", held]) {
      page.signOutASite(back);
      assert.equal(page.jar.get("consent"), answered, `handed "${held}", set again "${back}"`);
    }
  }
});

test("a choice made in another tab wins over the one a site sets again", () => {
  const page = loadPage({ held: DECLINED });
  page.answerElsewhere(THEN_ALLOWED);
  page.signOutASite(DECLINED);
  assert.equal(page.jar.get("consent"), THEN_ALLOWED);
});

test("a visitor who returns to the first answer on the sign-out page keeps that one", () => {
  const page = loadPage({ held: ALLOWED });
  page.answerElsewhere(THEN_DECLINED);
  page.reopen();
  page.click("allow");
  page.signOutASite("");
  assert.equal(page.jar.get("consent"), `${THEN_ALLOWED}~count=2`);
});

test("a choice made in another tab stays, also when it is the one the page was opened with again", () => {
  const page = loadPage({ held: DECLINED });
  for (const choice of [THEN_ALLOWED, `${THEN_DECLINED}~count=2`]) {
    page.answerElsewhere(choice);
    page.draw();
    assert.equal(page.jar.get("consent"), choice);
    page.signOutASite(DECLINED);
    assert.equal(page.jar.get("consent"), choice);
  }
});

test("an answer given while a site has the cookies cleared builds on the newest choice and survives the reload", async () => {
  const page = loadPage({ settings: ASKING, held: ALLOWED });
  page.answerElsewhere(THEN_DECLINED);
  page.clearCookies(ALLOWED);
  page.click("decline comfort");
  assert.deepEqual(page.logged, ["statistics:declined,preferences:declined"]);

  const measured = loadPage({ held: DECLINED });
  measured.reopen();
  measured.click("allow");
  const answered = measured.jar.get("consent");
  measured.clearCookies(DECLINED);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(measured.reloads, 1);
  assert.equal(measured.jar.get("consent"), answered);
});

test("a page that loads between the site and the sign-out page does not turn the older choice into the newest", () => {
  const page = loadPage({ held: ALLOWED });
  page.reopen();
  page.click("decline");
  const answered = page.jar.get("consent");
  page.clearCookies(ALLOWED);
  const other = loadPage({ config: { ai_url: "https://html.example.test/ai.html" }, cookies: { consent: page.jar.get("consent") } });
  other.notice().querySelector("button").listeners.click();
  page.jar.set("consent", other.jar.get("consent"));
  page.draw();
  assert.equal(page.jar.get("consent"), answered);
});

test("a choice made in another tab counts also when a site clears it before the page hears of it", () => {
  const page = loadPage({ held: ALLOWED });
  page.clearCookies(ALLOWED);
  page.tell("other", "1");
  page.tell("consent", THEN_DECLINED);
  page.draw();
  assert.equal(page.jar.get("consent"), THEN_DECLINED);
});

test("two sign-out pages end with the choice made last and fall quiet, whoever was handed what", () => {
  for (const older of [ALLOWED, "id-7~statistics=1~seen=1", THEN_ALLOWED]) {
    const first = loadPage({ held: older });
    first.reopen();
    first.click("decline");
    const answered = first.jar.get("consent");
    for (const held of [older, answered]) {
      const second = loadPage({ held });
      assert.equal(settled([first, second], older), answered, `${older}, handed ${held}`);
      assert.equal(settled([second, first], older), answered, `${older}, handed ${held}`);
    }
  }
});

test("a sign-out page that holds only the notice on AI systems leaves the answer of another one alone", () => {
  const notice = `id-9~ai=1~day=${dayAgo(0)}`;
  const pages = [loadPage({ held: ALLOWED }), loadPage({ held: notice })];
  assert.equal(settled(pages, notice), ALLOWED);
  assert.equal(settled(pages, ""), ALLOWED);
});

test("an answer that knows no older one wins over an older day, and on the same day only by allowing less", () => {
  for (const [held, other, wins] of [
    [ALLOWED, THEN_DECLINED, true],
    [DECLINED, THEN_ALLOWED, true],
    [THEN_ALLOWED, THEN_DECLINED, true],
    [THEN_DECLINED, THEN_ALLOWED, false],
    [THEN_ALLOWED.replace("~seen", "~preferences=0~seen"), THEN_DECLINED.replace("~seen", "~preferences=1~seen"), true],
  ]) {
    const unknown = other.replace("id-7", "id-1");
    const page = loadPage({ held });
    page.clearCookies("");
    page.answerElsewhere(unknown);
    page.signOutASite(held);
    assert.equal(page.jar.get("consent"), wins ? unknown : held, `${held} then ${other}`);
  }
});

test("a choice made in another tab counts also when the page had put the older one back before it heard of it", () => {
  const page = loadPage({ held: ALLOWED });
  page.signOutASite("");
  page.tell("consent", THEN_DECLINED);
  assert.equal(page.jar.get("consent"), THEN_DECLINED);
});

test("the notice on AI systems, confirmed elsewhere while the cookies are cleared, is no answer", () => {
  const page = loadPage({ held: DECLINED });
  const other = loadPage({ config: { ai_url: "https://html.example.test/ai.html" } });
  other.notice().querySelector("button").listeners.click();
  page.answerElsewhere(other.jar.get("consent"));
  page.draw();
  assert.equal(page.jar.get("consent"), DECLINED);
});

test("a sign-out page that was handed nothing takes a refusal from a site and asks before any permission", () => {
  assert.equal(loadPage({ held: "", cookies: { consent: DECLINED } }).dialog(), null);
  for (const back of [ALLOWED, THEN_ALLOWED]) {
    const page = loadPage({ held: "", cookies: { consent: back } });
    page.click("decline");
    const answered = page.jar.get("consent");
    page.signOutASite(back);
    assert.equal(page.jar.get("consent"), answered);
  }
});

test("a page counts on from every answer of today it has met, also from one it did not take", () => {
  const met = `${THEN_ALLOWED}~count=2`;
  const refusing = loadPage({ held: "", cookies: { consent: met } });
  refusing.click("decline");
  refusing.signOutASite(met);
  assert.equal(refusing.jar.get("consent"), THEN_DECLINED.replace("id-7", "id-1") + "~count=3");

  const tab = loadPage({ cookies: { consent: met } });
  tab.clearCookies("");
  tab.reopen();
  tab.click("decline");
  const page = loadPage({ held: met });
  assert.equal(settled([page], tab.jar.get("consent")), tab.jar.get("consent"));
});

test("a browser that tells no page about changed cookies keeps the choice as well", () => {
  const page = loadPage({ held: DECLINED, silent: true });
  page.signOutASite(DECLINED);
  assert.equal(page.jar.get("consent"), DECLINED);
});

test("a page that is no sign-out page puts no choice back", () => {
  const page = loadPage({ cookies: { consent: DECLINED } });
  page.signOutASite();
  assert.equal(page.jar.has("consent"), false);
});

test("a visitor without a choice gets none from the sign-out page", () => {
  const page = loadPage({ held: "" });
  assert.equal(page.jar.has("consent"), false);
  assert.notEqual(page.dialog(), null);
});

test("the question closes once the choice is back or was made in another tab", () => {
  const page = loadPage();
  page.answerElsewhere("id-7~ai=1");
  assert.notEqual(page.dialog(), null);
  page.answerElsewhere(DECLINED);
  assert.equal(page.dialog(), null);
});

test("a changed cookie closes the question only, not the settings the visitor opens after it", () => {
  const settings = "https://html.example.test/cookies.html";
  const page = loadPage({ settings: ASKING, config: { cookies_url: settings, domain: "other.test" } });
  page.click("decline all");
  page.follow(`${settings}#settings`);
  page.changeCookie("session", "1");
  assert.notEqual(page.dialog(), null);
});
