const { test, expect } = require("@playwright/test");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const {
  apiGetOnion,
  confirmKeycloakLogoutIfPrompted,
  gotoOnion,
  performKeycloakLoginExpectingDenial,
  tryLogoutViaMenusUntilSettled,
} = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { env, RUNS, callApi, lockIsOpen, saveUnchanged, signIn, signOut, withBiberAs } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("biber: the gate refuses a person without a role group", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(120_000)); // slowest step: the Keycloak round trip

  await gotoOnion(page, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
  await performKeycloakLoginExpectingDenial(page, env.biberUsername, env.biberPassword, env.canonicalDomain);

  const answer = await apiGetOnion(page.request, `${env.appBaseUrl}${RUNS}`, {
    failOnStatusCode: false,
    maxRedirects: 0,
    timeout: resolveTimeout(30_000),
  });
  expect(answer.status(), "a refused person must not read the runs").not.toBe(200);

  if (await tryLogoutViaMenusUntilSettled(page, resolveTimeout(15_000), resolveTimeout(5_000))) {
    await confirmKeycloakLogoutIfPrompted(page);
  }
  await forgetSessions(page.context());
  await gotoOnion(page, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
  await expect(page, "the gate must ask for a new sign-in").toHaveURL(/openid-connect\/auth/, { timeout: resolveTimeout(30_000) });
});

test("biber: as viewer reads the runs and never saves flows", async ({ page, request }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000)); // slowest step: the Keycloak round trip

  await withBiberAs(request, "viewer", async () => {
    await signIn(page, env.biberUsername, env.biberPassword);
    const saved = { viewer: await saveUnchanged(page) };
    expect(saved, "a viewer must not save flows").toEqual({ viewer: 401 });
    await signOut(page);
  });
});

test("biber: as editor reads the runs, saves flows only with the lock open, and installs nothing", async ({ page, request }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000)); // slowest step: the Keycloak round trip

  await withBiberAs(request, "editor", async () => {
    await signIn(page, env.biberUsername, env.biberPassword);
    const saved = { editor: await saveUnchanged(page) };
    expect(saved, "an editor saves flows while the lock is open").toEqual({ editor: lockIsOpen() ? 200 : 401 });
    const install = await callApi(page, "POST", "/editor/nodes", { module: "node-red-node-random" });
    expect(install.status, "nobody installs modules from the browser").toBeGreaterThanOrEqual(400);
    await signOut(page);
  });
});
