const { test, expect } = require("./onion-test");

const { decodeDotenvQuotedValue, gotoOnion } = require("./personas");
const { resolveTimeout } = require("./timeouts");
const {
  expectDashboardSignedOut,
  logOutThisDeviceFromAccountMenu,
  logoutEnv,
  openContext,
  signInToDashboard,
} = require("./logout-flow");

const CONSENT_DIALOG = "#infinito-consent";

/**
 * Args:
 *   context: the browser context to read.
 *   name: the name of the consent cookie.
 *   url: the address the cookie must reach.
 *
 * Returns:
 *   The choice, empty without one.
 */
async function choiceAt(context, name, url) {
  const held = (await context.cookies(url)).find((cookie) => cookie.name === name);
  return held ? held.value : "";
}

/**
 * Args:
 *   context: the browser context whose visitor answered the popup.
 *   name: the name of the consent cookie.
 *   url: the address the cookie must reach.
 *   days: how long ago the answer shall have been given.
 *
 * Returns:
 *   The choice as if the visitor had made it that day, empty without one.
 */
async function answeredEarlier(context, name, url, days) {
  const held = (await context.cookies(url)).find((cookie) => cookie.name === name);
  if (!held) return "";
  const day = new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);
  const value = `${held.value.replace(/~day=[^~]*/, "")}~day=${day}`;
  await context.addCookies([{ ...held, value }]);
  return value;
}

exports.register = function () {
  test.describe("logout-consent", () => {
    test("logout-consent: signing out keeps the choice of the consent popup", async ({ browser }) => {
      const raw = decodeDotenvQuotedValue(process.env.LEGAL_CHECK_JSON || "");
      test.skip(!raw, "LEGAL_CHECK_JSON is empty: this round deploys no legal pages, so nobody is asked for a choice");
      test.skip(logoutEnv.dashboardUrls.length === 0, "DASHBOARD_URLS_JSON is empty: the sign-out starts at the dashboard with OIDC");
      test.setTimeout(resolveTimeout(600_000)); // slowest step: a sign-in through Keycloak on every dashboard
      const { name } = JSON.parse(raw).consent_cookie;
      const context = await openContext(browser);
      try {
        const page = await context.newPage();
        const answered = [];
        for (const url of logoutEnv.dashboardUrls) {
          await signInToDashboard(page, url);
          const choice = await answeredEarlier(context, name, url, 30);
          if (choice) answered.push({ url, choice });
        }
        expect(answered.length, "the visitor of the run must have answered the popup on a dashboard").toBeGreaterThan(0);
        await gotoOnion(page, logoutEnv.dashboardUrls[0]);
        const handedBack = [];
        const signingOut = new Set();
        context.on("request", (request) => {
          if (new URL(request.url()).pathname === "/logout") signingOut.add(request);
        });
        context.on("requestfinished", (request) => signingOut.delete(request));
        context.on("requestfailed", (request) => signingOut.delete(request));
        context.on("response", (response) => {
          if (new URL(response.url()).pathname.endsWith("/consent/kept")) handedBack.push(response.status());
        });
        await logOutThisDeviceFromAccountMenu(page);
        await expect
          .poll(() => handedBack.includes(204) && signingOut.size === 0, {
            timeout: resolveTimeout(60_000),
            message: "a signed-out site must set the choice again itself",
          })
          .toBe(true);
        for (const { url, choice } of answered) {
          await expectDashboardSignedOut(page, url);
          await expect
            .poll(() => choiceAt(context, name, url), {
              timeout: resolveTimeout(60_000),
              message: `${url}: the sign-out must hand the choice back with the day it was made`,
            })
            .toBe(choice);
          await expect(page.locator(CONSENT_DIALOG), `${url}: nobody is asked twice`).toHaveCount(0);
        }
      } finally {
        await context.close();
      }
    });
  });
};
