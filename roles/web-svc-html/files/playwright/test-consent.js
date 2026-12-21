const { test, expect } = require("@playwright/test");

const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const DIALOG = "#infinito-consent[role='dialog']";
const SETTINGS = "#infinito-consent-settings";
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

async function choose(page, cookiesUrl, allowed) {
  await gotoOnion(page, `${cookiesUrl}#settings`);
  await page.locator(`${SETTINGS} input[name=statistics][value='${allowed ? "1" : "0"}']`).check();
  const reload = page.waitForEvent("load", { timeout: resolveTimeout(10_000) }).catch(() => null);
  await page.locator(`${SETTINGS} button`).click();
  await reload;
  await settle(page);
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
      await expect(dialog.locator("button").first(), "the popup must focus its first button").toBeFocused();
      const buttons = await dialog.locator("button").all();
      const asks = s.measured && s.before !== s.after;
      expect(buttons.length, "the popup asks with two buttons or informs with one").toBe(asks ? 2 : 1);
      if (asks) {
        const [decline, allow] = await Promise.all(buttons.map((button) => button.boundingBox()));
        expect(Math.round(decline.width), "allow and decline must look the same").toBe(Math.round(allow.width));
        expect(Math.round(decline.height), "allow and decline must look the same").toBe(Math.round(allow.height));
      }
      if (s.before === "none") {
        expect(requests, "no request may reach Matomo before consent at level none").toEqual([]);
      }
      if (s.before !== "full") {
        expect((await cookieNames(page)).filter((name) => STATISTICS_COOKIE.test(name)), "no statistics cookie before consent").toEqual([]);
      }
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

      await choose(page, s.cookies, true);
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

      await choose(page, s.cookies, false);
      expect((await cookieNames(page)).filter((name) => STATISTICS_COOKIE.test(name)), "a withdrawal removes the statistics cookies").toEqual([]);
      requests.length = 0;
      await gotoOnion(page, `${s.base}/`);
      await settle(page);
      expect(requests, "after a withdrawal nothing reaches Matomo").toEqual([]);
      expect(logged.length, "every choice is logged").toBeGreaterThanOrEqual(3);
      expect(logged.every((status) => status === 204), "the consent log answers 204").toBe(true);
    });
  });
};
