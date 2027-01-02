const { test, expect } = require("./onion-test");

const { apiGetOnion, gotoOnion } = require("./personas");
const { resolveTimeout } = require("./timeouts");
const { confirmLogoutOnThisDevice, logoutEnv, openContext, signInToDashboard } = require("./logout-flow");

/**
 * Args:
 *   page: the page whose cookies the request sends and updates.
 *   url: the URL to request without following a redirect.
 */
function answerOf(page, url) {
  return apiGetOnion(page.request, url, { maxRedirects: 0, timeout: resolveTimeout(30_000) });
}

/**
 * Args:
 *   page: the page that opens the address.
 *   url: the URL to open.
 *
 * Returns:
 *   The first answer the browser gets for the URL, before it follows a redirect.
 */
async function firstAnswerOf(page, url) {
  const [first] = await Promise.all([
    page.waitForResponse((response) => response.url() === url, { timeout: resolveTimeout(120_000) }),
    gotoOnion(page, url, { waitUntil: "commit" }),
  ]);
  return first;
}

exports.register = function () {
  test.describe("logout-session-watch", () => {
    test("logout-session-watch: the first onion request after a clearnet logout is swept", async ({ browser }) => {
      test.skip(logoutEnv.dashboardUrls.length === 0, "DASHBOARD_URLS_JSON is empty: biber signs in to Keycloak through the dashboard");
      test.skip(
        logoutEnv.proxyTargetUrls.length < 2,
        "this pass reaches one network only: no oauth2-proxy app that admits every realm user has an onion sibling, or the clearnet pass has no Tor proxy to reach it",
      );
      test.setTimeout(resolveTimeout(600_000));
      const { href, origin, hostname } = new URL(logoutEnv.proxyTargetUrls[1]);
      const node = hostname.split(".").slice(-2).join(".");
      const context = await openContext(browser);
      try {
        const page = await context.newPage();
        await signInToDashboard(page, logoutEnv.dashboardUrls[0]);
        await gotoOnion(page, `${origin}/oauth2/start?rd=%2F`);
        await page.waitForURL((landed) => landed.origin === origin, { timeout: resolveTimeout(120_000) });
        expect((await answerOf(page, `${origin}/oauth2/auth`)).status(), `${origin}: biber must be signed in`).toBe(202);

        await confirmLogoutOnThisDevice(page);
        const namesTheNode = (await page.content()).includes(node);
        expect(namesTheNode, "the clearnet logout page must not name the onion node").toBe(false);

        const swept = await firstAnswerOf(page, href);
        expect(swept.status(), `${href}: the proxy must answer in place of the app`).toBe(302);
        expect(swept.headers().location, "the sweep must stay on the same address").toBe(href);
        expect(
          (await answerOf(page, `${origin}/oauth2/auth`)).status(),
          `${origin}: the session must be gone without waiting for a cookie_refresh`,
        ).toBe(401);
      } finally {
        await context.close();
      }
    });
  });
};
