const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { expectNoCspViolations, gotoOnion, requireDotenvValue } = require("./personas");
const { isTorHost } = require("./personas/utils/network");
const {
  ACTION,
  SIGNED_IN,
  administrator,
  biber,
  deletePage,
  publishPage,
  signInLocally,
  signInViaKeycloak,
  takeOffline,
  withBiberInGroup,
  withSession,
} = require("./drupal-session");

test.use({ ignoreHTTPSErrors: true });

const platformDomain = requireDotenvValue(process.env.DOMAIN_PRIMARY, "DOMAIN_PRIMARY");

/**
 * Args:
 *   page: Playwright page to listen on.
 * Returns:
 *   string[]: live list of the hosts outside the platform that the page asked.
 */
function foreignHosts(page) {
  const hosts = [];
  page.on("request", (request) => {
    const { hostname, protocol } = new URL(request.url());
    if (!protocol.startsWith("http")) return;
    if (!isTorHost(hostname) && !`.${hostname}`.endsWith(`.${platformDomain}`)) hosts.push(hostname);
  });
  return hosts;
}

/**
 * Args:
 *   browser: Playwright browser.
 *   signIn: async function that signs the author in on the page it gets.
 *   author: name that makes the title of the page readable.
 */
async function expectVisitorReadsPageOf(browser, signIn, author) {
  const title = `Notice by ${author} ${Date.now()}`;
  const text = `Opening hours checked at ${new Date().toISOString()}`;

  await withSession(browser, async (page) => {
    await signIn(page);
    const authorHosts = foreignHosts(page);
    const address = await publishPage(page, title, text);
    try {
      await expectNoCspViolations(page, null, "published page as its author");
      expect(authorHosts, "writing a page must not ask a foreign host").toEqual([]);

      await withSession(browser, async (visitor) => {
        const visitorHosts = foreignHosts(visitor);
        await gotoOnion(visitor, address);
        await expect(visitor.locator(SIGNED_IN), "the visitor must have no session").toHaveCount(0);
        await expect(visitor.getByRole("heading", { name: title })).toBeVisible(ACTION);
        await expect(visitor.getByText(text)).toBeVisible(ACTION);
        await expectNoCspViolations(visitor, null, "published page as a visitor");
        expect(visitorHosts, "reading a page must not ask a foreign host").toEqual([]);

        await takeOffline(page, address);
        expect((await gotoOnion(visitor, address)).status(), "a page that is offline must be closed to visitors").toBe(403);
      });
    } finally {
      await deletePage(page, address);
    }
  });
}

test("biber: signs in as an editor, publishes a page that a visitor reads and takes it offline", async ({ browser, request }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(240_000)); // one group change, one provider sign-in, one editor page and its deletion

  await withBiberInGroup(request, "editor", () =>
    expectVisitorReadsPageOf(browser, (page) => signInViaKeycloak(page, biber), "an editor"),
  );
});

test("administrator: signs in at Drupal's own form, publishes a page that a visitor reads and takes it offline", async ({ browser }) => {
  test.setTimeout(resolveTimeout(180_000)); // one local sign-in, one editor page and its deletion

  await expectVisitorReadsPageOf(browser, (page) => signInLocally(page, administrator), "the administrator");
});
