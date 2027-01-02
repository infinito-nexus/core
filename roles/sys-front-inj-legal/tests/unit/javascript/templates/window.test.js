// covers: roles/sys-front-inj-legal/templates/consent.js.j2

const test = require("node:test");
const assert = require("node:assert/strict");

const { ASKING, DIALOG_TOP, LABELS, WINDOW_HEIGHT, loadPage } = require("./consent-page.js");

test("the purpose of each question, the measurement and the reach of the answer stand in sight, not only in the part to unfold", () => {
  const unmeasured = { measured: false, statistics: { before: "none", after: "none" } };
  for (const [config, consent, said] of [
    [{}, "", "to count to remember a measurement every site"],
    [unmeasured, "", "to count to remember every site"],
    [{}, "id-0~preferences=1~seen=1", "to count a measurement every site"],
    [{}, "id-0~statistics=1~seen=1", "to remember every site"],
  ]) {
    const page = loadPage({ settings: ASKING, config, cookies: consent ? { consent } : {} });
    assert.equal(page.dialog().children.find(({ tag }) => tag === "p").textContent.trim(), said);
  }
});

test("the window names its own language and direction, whatever the page around it says", () => {
  for (const [language, code] of [["de-AT", "de"], ["fr-FR", "en"]]) {
    const { lang, dir } = loadPage({ settings: ASKING, language }).dialog();
    assert.deepEqual([lang, dir], [code, "ltr"]);
  }
});

test("a browser that cannot construct style sheets asks too and gets the style as an element", () => {
  const page = loadPage({ settings: ASKING, sheets: false });
  assert.notEqual(page.dialog(), null);
  assert.deepEqual(page.head.children.map(({ tag }) => tag), ["style"]);
  page.click(LABELS.en.consent_decline_all);
  assert.deepEqual(page.logged, ["statistics:declined,preferences:declined"]);
  assert.deepEqual(loadPage({ settings: ASKING }).head.children, []);
});

test("the icon of the window is no image of the page, which an application counts or styles", () => {
  const parts = loadPage({ settings: ASKING }).dialog().all();
  assert.equal(parts.some(({ tag }) => tag === "svg"), false);
  const [frame] = parts.filter(({ shadow }) => shadow);
  assert.equal(frame.attributes["aria-hidden"], "true");
  assert.deepEqual(frame.shadow.children.map(({ tag }) => tag), ["svg"]);
});

test("the page can be scrolled above the window while it is open, and is as long as before after the answer", () => {
  const page = loadPage({ settings: ASKING });
  const room = () => page.body.all().find((element) => element.id === "infinito-consent-room");
  const covered = `${WINDOW_HEIGHT - DIALOG_TOP}px`;
  assert.equal(page.properties.get("--consent-height"), covered);
  assert.equal(room().style.top, `${WINDOW_HEIGHT}px`);
  assert.equal(room().style.height, `calc(${covered} + var(--menu-strip, 0px))`);
  assert.equal(page.root.style.scrollPaddingBottom, room().style.height);
  page.click(LABELS.en.consent_decline_all);
  assert.equal(room(), undefined);
  assert.equal(page.properties.size, 0);
  assert.equal(page.root.style.scrollPaddingBottom, "");
});

test("a window the application or a content blocker hides leaves no empty space, and gets it back once it shows again", () => {
  const page = loadPage({ settings: ASKING });
  const room = () => page.body.all().find((element) => element.id === "infinito-consent-room").style.height;
  const shown = room();
  page.resizeDialog(0);
  assert.deepEqual([room(), page.root.style.scrollPaddingBottom], ["", ""]);
  page.resizeDialog(200);
  assert.deepEqual([room(), page.root.style.scrollPaddingBottom], [shown, shown]);
});
