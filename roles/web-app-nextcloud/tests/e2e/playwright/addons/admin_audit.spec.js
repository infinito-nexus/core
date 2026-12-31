const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("../timeouts");
const { skipUnlessAddonEnabled } = require("../addon-gating");
const shared = require("../_shared");

test.use({ ignoreHTTPSErrors: true });

test("admin_audit addon: Nextcloud runs the app that records sign-ins and administration", async ({ browser }) => {
  skipUnlessAddonEnabled("admin_audit");
  test.setTimeout(resolveTimeout(120_000));

  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await context.newPage();

  try {
    await shared.loginToStandaloneNextcloud(page);

    const enabledAppsUrl = new URL(
      "ocs/v2.php/cloud/apps?filter=enabled&format=json",
      shared.env.nextcloudBaseUrl,
    ).toString();
    const enabledAppsResponse = await page.request.get(enabledAppsUrl, {
      headers: { "OCS-APIRequest": "true", Accept: "application/json" },
    });
    expect(
      enabledAppsResponse.ok(),
      "the list of enabled apps must answer the administrator's session",
    ).toBeTruthy();

    const enabledApps = (await enabledAppsResponse.json())?.ocs?.data?.apps;
    expect(
      enabledApps,
      "without admin_audit no successful sign-in and no account change reaches the log",
    ).toContain("admin_audit");
  } finally {
    await page.close().catch(() => {});
    await context.close().catch(() => {});
  }
});
