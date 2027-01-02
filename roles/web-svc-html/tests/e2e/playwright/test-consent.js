const { test, expect } = require("@playwright/test");

const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl } = require("./personas");
const { isServiceEnabled, skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const DIALOG = "#infinito-consent[role='dialog']";
const SETTINGS = "#infinito-consent-settings";
const CHOICES = "div > button";
const MENU = "#infinito-menu";
const LOW_WINDOW = { width: 844, height: 390 };
const RAISED_TAB = "32px";
const CONSENT_COOKIE = "infinito_consent";
const STATISTICS_COOKIE = /^_pk_/;

function env(value) {
  return decodeDotenvQuotedValue(value || "");
}

function settings() {
  return {
    base: normalizeBaseUrl(process.env.APP_BASE_URL || ""),
    popup: env(process.env.LEGAL_POPUP_ENABLED) === "true",
    measured: env(process.env.MATOMO_SERVICE_ENABLED) === "true",
    matomo: env(process.env.MATOMO_BASE_URL),
    cookies: env(process.env.LEGAL_COOKIES_URL),
    before: env(process.env.STATISTICS_BEFORE_CONSENT),
    after: env(process.env.STATISTICS_AFTER_CONSENT),
  };
}

function watchMatomo(page, matomo) {
  const seen = [];
  page.on("request", (request) => {
    if (matomo && request.url().startsWith(matomo)) {
      seen.push(request.url());
    }
  });
  return seen;
}

async function cookieNames(page) {
  return (await page.context().cookies()).map((cookie) => cookie.name);
}

async function consentValue(page) {
  const cookie = (await page.context().cookies()).find((entry) => entry.name === CONSENT_COOKIE);
  return cookie ? cookie.value : "";
}

async function settle(page) {
  await page.waitForLoadState("networkidle", { timeout: resolveTimeout(30_000) }).catch(() => {});
}

async function choose(page, cookiesUrl, category, allowed) {
  await gotoOnion(page, `${cookiesUrl}#settings`);
  await page.locator(`${SETTINGS} input[name=${category}][value='${allowed ? "1" : "0"}']`).check();
  const reload = page.waitForEvent("load", { timeout: resolveTimeout(10_000) }).catch(() => null);
  await page.locator(`${SETTINGS} button`).click();
  await reload;
  await settle(page);
}

async function question(page) {
  const raw = await page.locator("script[data-config]").first().getAttribute("data-config");
  return JSON.parse(raw).consent;
}

async function comfortSettings(page) {
  const { remove } = await question(page);
  return Object.fromEntries(
    Object.entries(remove).map(([kind, patterns]) => [kind, patterns.map((name) => name.replaceAll("*", "x"))]),
  );
}

async function remember(page, base, names) {
  await page.context().addCookies(names.cookie.map((name) => ({ name, value: "1", url: base })));
  await page.evaluate(({ local_storage, session_storage }) => {
    local_storage.forEach((name) => window.localStorage.setItem(name, "1"));
    session_storage.forEach((name) => window.sessionStorage.setItem(name, "1"));
  }, names);
}

async function remembered(page, names) {
  const keys = await page.evaluate(() => [...Object.keys(window.localStorage), ...Object.keys(window.sessionStorage)]);
  const held = [...(await cookieNames(page)), ...keys];
  return Object.values(names).flat().filter((name) => held.includes(name));
}

async function colours(button) {
  return button.evaluate((element) => {
    const { color, backgroundColor, borderColor } = window.getComputedStyle(element);
    return { color, backgroundColor, borderColor };
  });
}

async function outsideLowerEdge(dialog) {
  return dialog.evaluate((element) => {
    const box = element.getBoundingClientRect();
    return {
      left: Math.abs(Math.round(box.left)),
      right: Math.abs(Math.round(document.documentElement.clientWidth - box.right)),
      bottom: Math.abs(Math.round(window.innerHeight - box.bottom)),
    };
  });
}

async function expectMenuAbove(page, dialog) {
  const menu = page.locator(MENU).locator("nav:visible, .tab:visible").first();
  await expect(menu, "the menu bar or its tab is on the page").toBeVisible();
  const overlap = async () => {
    const [own, bar] = await Promise.all([menu.boundingBox(), dialog.boundingBox()]);
    return Math.round(own.y + own.height - bar.y);
  };
  await expect.poll(overlap, { message: "the menu stands above the consent bar" }).toBeLessThanOrEqual(0);
}

async function unfoldOnLowWindow(page, base) {
  await page.setViewportSize(LOW_WINDOW);
  await gotoOnion(page, `${base}/`);
  await settle(page);
  const dialog = page.locator(DIALOG);
  await expect(dialog, "the popup must show on the first visit").toBeVisible();
  const categories = dialog.locator("summary");
  if ((await categories.count()) > 0) await categories.click();
  return dialog;
}

async function showMenu(page, folded) {
  const nav = page.locator(`${MENU} nav`);
  if ((await nav.isHidden()) !== folded) {
    await page.locator(folded ? `${MENU} .fold` : `${MENU} .tab`).click();
  }
  await expect(nav).toBeVisible({ visible: !folded });
}

async function partInSight(element, frame) {
  const [own, outer] = await Promise.all([element.boundingBox(), frame.boundingBox()]);
  const top = Math.max(0, own.y, outer.y);
  const bottom = Math.min(LOW_WINDOW.height, own.y + own.height, outer.y + outer.height);
  return Math.max(0, bottom - top) / own.height;
}

exports.register = function () {
  test.describe("consent popup", () => {
    test.beforeEach(async ({ page }) => {
      await page.context().clearCookies();
    });

    test("consent: the popup informs or asks with equal buttons and keeps statistics at the level before consent", async ({ page }) => {
      const s = settings();
      test.skip(!s.popup, "LEGAL_POPUP_ENABLED is not true");
      const requests = watchMatomo(page, s.matomo);
      await gotoOnion(page, `${s.base}/`);
      await settle(page);
      const dialog = page.locator(DIALOG);
      await expect(dialog, "the popup must show on the first visit").toBeVisible();
      await expect(dialog, "the popup must take the focus itself, so no answer looks chosen").toBeFocused();
      const { ask } = await question(page);
      if (s.before !== s.after) {
        expect(ask, "a level that consent changes is asked about").toContain("statistics");
      }
      const buttons = await dialog.locator(CHOICES).all();
      expect(buttons.length, "the popup asks with two buttons or informs with one").toBe(ask.length > 0 ? 2 : 1);
      const single = dialog.locator("details input[type=checkbox]");
      expect(await single.count(), "several categories can be picked one by one").toBe(ask.length > 1 ? ask.length : 0);
      expect(await single.evaluateAll((inputs) => inputs.filter((input) => input.checked).length), "nothing is picked in advance").toBe(0);
      if (ask.length > 0) {
        const [decline, allow] = await Promise.all(buttons.map((button) => button.boundingBox()));
        expect(Math.round(decline.width), "allow and decline must look the same").toBe(Math.round(allow.width));
        expect(Math.round(decline.height), "allow and decline must look the same").toBe(Math.round(allow.height));
        const [declineColours, allowColours] = await Promise.all(buttons.map(colours));
        expect(declineColours, "allow and decline must have the same colours").toEqual(allowColours);
      }
      expect(await outsideLowerEdge(dialog), "the bar fills the lower edge of the window").toEqual({ left: 0, right: 0, bottom: 0 });
      if (isServiceEnabled("menu")) await expectMenuAbove(page, dialog);
      if (s.before === "none") {
        expect(requests, "no request may reach Matomo before consent at level none").toEqual([]);
      }
      if (s.before !== "full") {
        expect((await cookieNames(page)).filter((name) => STATISTICS_COOKIE.test(name)), "no statistics cookie before consent").toEqual([]);
      }
    });

    test("consent: on a low window the raised tab of the menu stays in sight above the unfolded question", async ({ page }) => {
      const s = settings();
      test.skip(!s.popup, "LEGAL_POPUP_ENABLED is not true");
      skipUnlessServiceEnabled("menu");
      const dialog = await unfoldOnLowWindow(page, s.base);
      await showMenu(page, true);
      await page.locator(MENU).evaluate((host, offset) => host.style.setProperty("--menu-tab-offset", offset), RAISED_TAB);
      const tab = page.locator(`${MENU} .tab`);
      expect(await partInSight(tab, tab), "the whole tab stands inside the window").toBe(1);
      await expectMenuAbove(page, dialog);
    });

    test("consent: on a low window a list of the menu has room for an entry above the unfolded question", async ({ page }) => {
      const s = settings();
      test.skip(!s.popup, "LEGAL_POPUP_ENABLED is not true");
      skipUnlessServiceEnabled("menu");
      await unfoldOnLowWindow(page, s.base);
      await showMenu(page, false);
      await page.locator(`${MENU} nav .entries button[aria-controls]:visible`).first().click();
      const list = page.locator(`${MENU} .popup:visible`).first();
      expect(await partInSight(list.locator("li").first(), list), "the first entry of the list is in sight").toBe(1);
    });

    test("consent: decline, allow in the settings, then withdraw", async ({ page }) => {
      const s = settings();
      test.skip(!s.popup || !s.measured || s.before === s.after, "nothing for the visitor to decide");
      test.skip(!s.cookies, "LEGAL_COOKIES_URL is empty");
      test.setTimeout(resolveTimeout(180_000));
      const requests = watchMatomo(page, s.matomo);
      const logged = [];
      page.on("response", (response) => {
        if (response.url().includes("/.infinito/legal/consent?")) {
          logged.push(response.status());
        }
      });

      await gotoOnion(page, `${s.base}/`);
      await page.locator(`${DIALOG} button`).first().click();
      await settle(page);
      expect(await consentValue(page), "declining records statistics=0").toContain("~statistics=0");
      requests.length = 0;
      await gotoOnion(page, `${s.base}/`);
      await settle(page);
      expect(requests, "a declined visitor sends nothing to Matomo").toEqual([]);

      await choose(page, s.cookies, "statistics", true);
      expect(await consentValue(page), "allowing records statistics=1").toContain("~statistics=1");
      requests.length = 0;
      await gotoOnion(page, `${s.base}/`);
      await settle(page);
      if (s.after !== "none") {
        expect(requests.length, "an allowing visitor is measured").toBeGreaterThan(0);
      }
      if (s.after === "full") {
        await expect.poll(async () => (await cookieNames(page)).some((name) => STATISTICS_COOKIE.test(name))).toBe(true);
      }

      await choose(page, s.cookies, "statistics", false);
      expect((await cookieNames(page)).filter((name) => STATISTICS_COOKIE.test(name)), "a withdrawal removes the statistics cookies").toEqual([]);
      requests.length = 0;
      await gotoOnion(page, `${s.base}/`);
      await settle(page);
      expect(requests, "after a withdrawal nothing reaches Matomo").toEqual([]);
      expect(logged.length, "every choice is logged").toBeGreaterThanOrEqual(3);
      expect(logged.every((status) => status === 204), "the consent log answers 204").toBe(true);
    });

    test("consent: comfort settings stay on a page only while the visitor allows them", async ({ page }) => {
      const s = settings();
      test.skip(!s.cookies, "LEGAL_COOKIES_URL is empty");
      test.setTimeout(resolveTimeout(120_000));
      await gotoOnion(page, `${s.base}/`);
      const names = await comfortSettings(page);
      const all = Object.values(names).flat();
      test.skip(all.length === 0, "no role of this site declares comfort settings");

      await remember(page, s.base, names);
      await gotoOnion(page, `${s.base}/`);
      expect(await remembered(page, names), "nothing is kept before the answer").toEqual([]);

      await choose(page, s.cookies, "preferences", true);
      expect(await consentValue(page), "allowing records preferences=1").toContain("~preferences=1");
      await remember(page, s.base, names);
      await gotoOnion(page, `${s.base}/`);
      expect(await remembered(page, names), "allowed comfort settings stay").toEqual(all);

      await choose(page, s.cookies, "preferences", false);
      expect(await remembered(page, names), "a withdrawal deletes them").toEqual([]);
    });
  });
};
