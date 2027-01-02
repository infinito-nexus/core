const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { apiGetOnion, performKeycloakLoginExpectingDenial } = require("./personas");
const {
  env,
  expectAdministration,
  expectKeycloak,
  newPadName,
  padText,
  signIn,
  withBiberInGroup,
} = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

async function adminStatus(page, pathname) {
  const response = await apiGetOnion(page.request, `${env.baseUrl}${pathname}`, {
    maxRedirects: 0,
    failOnStatusCode: false,
    timeout: resolveTimeout(30_000),
  });
  return response.status();
}

test("biber: without a group of Etherpad the gate refuses the sign-in", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000));
  await expectKeycloak(page, "/");
  await performKeycloakLoginExpectingDenial(page, env.biberUsername, env.biberPassword, env.canonicalDomain);
  const response = await apiGetOnion(page.request, `${env.baseUrl}/`, {
    maxRedirects: 0,
    failOnStatusCode: false,
    timeout: resolveTimeout(30_000),
  });
  expect(response.status(), "The refused sign-in MUST NOT leave a session behind").not.toBe(200);
});

test("biber: the user group opens a new pad and is refused at the administration page", async ({ browser, page }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(300_000));
  await withBiberInGroup(browser, env.userGroup, async () => {
    await signIn(page, env.biberUsername, env.biberPassword, "/");
    const pad = newPadName("rbac");
    await page.locator("#padname").fill(pad, { timeout: resolveTimeout(60_000) });
    await page.locator("#go2Name button[type='submit']").click();
    await page.waitForURL(`${env.baseUrl}/p/${pad}`, { timeout: resolveTimeout(60_000) });
    await expect(padText(page), "The user group MUST create and open a pad from the start page").toBeVisible({
      timeout: resolveTimeout(60_000),
    });
    for (const pathname of ["/admin/", "/admin-auth/"]) {
      expect(
        [302, 403],
        `${pathname} MUST be refused to the user group, or sent to the page where one asks for access`
      ).toContain(await adminStatus(page, pathname));
    }
  });
});

test("rbac: the administrator opens the administration page", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(240_000));
  await signIn(page, env.adminUsername, env.adminPassword, "/");
  await expectAdministration(page);
  expect(await adminStatus(page, "/admin-auth/"), "The administrator group MUST get an administrator session").toBe(200);
});
