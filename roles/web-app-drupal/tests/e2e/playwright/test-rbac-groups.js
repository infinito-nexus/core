const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { gotoOnion } = require("./personas");
const { SIGNED_IN, administrator, base, biber, signInViaKeycloak, withBiberInGroup, withSession } = require("./drupal-session");

test.use({ ignoreHTTPSErrors: true });

const ADMINISTRATION = "/admin";
const ACCOUNTS = "/admin/people";
const WRITING = "/node/add/page";

const statusOf = async (page, path) => (await gotoOnion(page, `${base}${path}`)).status();

test("guest: opens neither the administration nor the page editor", async ({ browser }) => {
  await withSession(browser, async (page) => {
    expect(await statusOf(page, ADMINISTRATION)).toBe(403);
    expect(await statusOf(page, WRITING)).toBe(403);
  });
});

test("biber: signs in without a group and opens neither the administration nor the page editor", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");

  await withSession(browser, async (page) => {
    await signInViaKeycloak(page, biber);
    expect(await statusOf(page, ADMINISTRATION)).toBe(403);
    expect(await statusOf(page, WRITING)).toBe(403);
    await expect(page.locator(SIGNED_IN), "the refusal must come from the missing role, not from a lost session").toBeAttached();
  });
});

test("biber: the editor group opens the page editor but not the accounts, and leaving it closes the editor at the next sign-in", async ({
  browser,
  request,
}) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(240_000)); // two group changes and two provider sign-ins

  await withBiberInGroup(request, "editor", () =>
    withSession(browser, async (page) => {
      await signInViaKeycloak(page, biber);
      expect(await statusOf(page, WRITING)).toBe(200);
      expect(await statusOf(page, ACCOUNTS)).toBe(403);
    }),
  );

  await withSession(browser, async (page) => {
    await signInViaKeycloak(page, biber);
    expect(await statusOf(page, WRITING)).toBe(403);
    expect(await statusOf(page, ADMINISTRATION)).toBe(403);
  });
});

test("biber: the administrator group opens the administration, and leaving it closes it at the next sign-in", async ({
  browser,
  request,
}) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(240_000)); // two group changes and two provider sign-ins

  await withBiberInGroup(request, "administrator", () =>
    withSession(browser, async (page) => {
      await signInViaKeycloak(page, biber);
      expect(await statusOf(page, ACCOUNTS)).toBe(200);
    }),
  );

  await withSession(browser, async (page) => {
    await signInViaKeycloak(page, biber);
    expect(await statusOf(page, ACCOUNTS)).toBe(403);
    expect(await statusOf(page, ADMINISTRATION)).toBe(403);
  });
});

test("administrator: the platform administrator uses the local administrator account through Keycloak", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");

  await withSession(browser, async (page) => {
    await signInViaKeycloak(page, administrator);
    expect(await statusOf(page, ACCOUNTS)).toBe(200);
    await gotoOnion(page, `${base}/user`);
    expect(new URL(page.url()).pathname, "Keycloak must open user 1 and no second account").toBe("/user/1");
  });
});
