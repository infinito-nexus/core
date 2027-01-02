const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("../timeouts");
const { skipUnlessAddonEnabled } = require("../addon-gating");
const { skipUnlessServiceEnabled } = require("../service-gating");
const shared = require("../_shared");
const { apiFetchOnion } = require("../personas");

const APP_CLIENT = 'MediaBrowser Client="playwright", Device="native-app", DeviceId="infinito-native-app", Version="1.0.0"';

test.use({ ignoreHTTPSErrors: true });

test.beforeEach(shared.beforeEach);

test("addon sso-authentication: biber signs in via the SSO/OIDC plugin and lands on the Jellyfin home", async ({ page }) => {
  skipUnlessAddonEnabled("sso-authentication");
  test.setTimeout(resolveTimeout(90_000));
  expect(shared.env.biberUsername, "BIBER_USERNAME must be set").toBeTruthy();
  expect(shared.env.biberPassword, "BIBER_PASSWORD must be set").toBeTruthy();
  expect(shared.env.oidcIssuerUrl, "OIDC_ISSUER_URL must be set").toBeTruthy();

  await shared.signInViaOidc(page, shared.env.biberUsername, shared.env.biberPassword, "biber-oidc");
  await expect(page.locator("body")).toContainText(/home|library|media|jellyfin/i, { timeout: resolveTimeout(60_000) });
  const user = await shared.sessionUser(page, "biber-oidc");
  expect(user.Name, "the Jellyfin account the SSO plugin signs biber into must carry the username claim").toBe(shared.env.biberUsername);
  await shared.logout(page, "biber-oidc");
});

test("administrator: beside SSO the server lists the directory plugin only while the native apps are switched on", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  skipUnlessAddonEnabled("sso-authentication");
  const { plugin } = await shared.directoryPlugin(page);
  expect(Boolean(plugin), "GET /Plugins must name the directory plugin exactly while the native apps are on").toBe(shared.env.nativeAppsOpen);
});

test("biber: without the native apps the API refuses the directory password inside and outside the app group", async ({ browser, page }) => {
  skipUnlessServiceEnabled("sso");
  skipUnlessAddonEnabled("sso-authentication");
  test.skip(shared.env.nativeAppsOpen, "the native apps are switched on");
  test.setTimeout(resolveTimeout(180_000));
  const { biberUsername, biberPassword, nativeAppsGroupPath } = shared.env;
  expect(biberUsername, "BIBER_USERNAME must be set").toBeTruthy();
  expect(biberPassword, "BIBER_PASSWORD must be set").toBeTruthy();

  await shared.signInViaOidc(page, biberUsername, biberPassword, "biber-oidc");
  const statuses = {};
  statuses.outsider = (await shared.authenticateByName(page, biberUsername, biberPassword)).status();
  await shared.withBiberInGroup(browser, nativeAppsGroupPath, async () => {
    statuses["native-app-user"] = (await shared.authenticateByName(page, biberUsername, biberPassword)).status();
  });
  expect(statuses, "POST /Users/AuthenticateByName must refuse the directory password").toEqual({
    outsider: 401,
    "native-app-user": 401,
  });
  await shared.logout(page, "biber-oidc");
});

test("guest: an account made by the SSO sign-in takes no sign-in without a password", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  skipUnlessAddonEnabled("sso-authentication");
  test.setTimeout(resolveTimeout(120_000));
  const { biberUsername, biberPassword, jellyfinBaseUrl } = shared.env;
  await shared.signInViaOidc(page, biberUsername, biberPassword, "biber-oidc");
  const biber = await shared.sessionUser(page, "biber-oidc");
  await shared.logout(page, "biber-oidc");

  const attempts = [
    ["/Users/AuthenticateByName", { Username: biberUsername, Pw: "" }],
    ["/Users/AuthenticateByName", { Username: biberUsername, Pw: null }],
    ["/Users/AuthenticateByName", { Username: biberUsername }],
    ["/Users/AuthenticateByName", { Username: biberUsername, Pw: "x", pw: "" }],
    ["/users/authenticatebyname/", { username: biberUsername, pw: "" }],
    ["/emby/Users/AuthenticateByName", { Username: biberUsername, Pw: "" }],
    [`/Users/${biber.Id}/Authenticate?pw=`, {}],
  ];
  const signedIn = [];
  for (const [path, data] of attempts) {
    const answer = await apiFetchOnion(page.request, `${jellyfinBaseUrl}${path}`, {
      method: "POST",
      headers: { "X-Emby-Authorization": APP_CLIENT },
      data,
    });
    if (![401, 403].includes(answer.status())) signedIn.push(`${path} ${Object.keys(data)}: ${answer.status()}`);
  }
  expect(signedIn, "every sign-in without a password must be refused").toEqual([]);
});

test("biber: a native app signs in through Quick Connect once the SSO session confirms its code", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  skipUnlessAddonEnabled("sso-authentication");
  test.setTimeout(resolveTimeout(120_000));
  const { biberUsername, biberPassword, jellyfinBaseUrl } = shared.env;
  expect(biberUsername, "BIBER_USERNAME must be set").toBeTruthy();
  expect(biberPassword, "BIBER_PASSWORD must be set").toBeTruthy();

  await shared.signInViaOidc(page, biberUsername, biberPassword, "biber-oidc");
  const app = { "X-Emby-Authorization": APP_CLIENT };
  const initiated = await apiFetchOnion(page.request, `${jellyfinBaseUrl}/QuickConnect/Initiate`, { method: "POST", headers: app });
  expect(initiated.status(), "POST /QuickConnect/Initiate must hand the app a code").toBe(200);
  const { Code: code, Secret: secret } = await initiated.json();

  const confirmed = await apiFetchOnion(page.request, `${jellyfinBaseUrl}/QuickConnect/Authorize?code=${encodeURIComponent(code)}`, {
    method: "POST",
    headers: { "X-Emby-Token": await shared.sessionToken(page, "biber-oidc") },
  });
  expect(confirmed.status(), "the SSO session must be allowed to confirm the code").toBe(200);

  const signedIn = await apiFetchOnion(page.request, `${jellyfinBaseUrl}/Users/AuthenticateWithQuickConnect`, {
    method: "POST",
    headers: app,
    data: { Secret: secret },
  });
  expect(signedIn.status(), "POST /Users/AuthenticateWithQuickConnect must sign the app in").toBe(200);
  expect((await signedIn.json()).User.Name, "the app must be signed in as the user who confirmed the code").toBe(biberUsername);
  await shared.logout(page, "biber-oidc");
});
