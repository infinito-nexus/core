const { test, expect } = require("@playwright/test");
const { skipUnlessAddonEnabled } = require("../addon-gating");
const { skipUnlessServiceEnabled } = require("../service-gating");
const { resolveTimeout } = require("../timeouts");
const { gotoOnion } = require("../personas");
const shared = require("../_shared");

test("addon infinito-signin-log: WordPress still refuses a wrong password while the sign-in log is loaded", async ({
  browser,
}) => {
  skipUnlessAddonEnabled("infinito-signin-log");
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(120_000));

  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await context.newPage();

  try {
    const refused = await context.request.post(`${shared.env.wpBaseUrl}/wp-login.php`, {
      form: {
        log: shared.env.localAdminUsername,
        pwd: "not-the-password",
        "wp-submit": "Log In",
      },
      failOnStatusCode: false,
      timeout: resolveTimeout(60_000),
    });
    expect(refused.status(), "a refused sign-in must answer with the form, not with an error of the plugin").toBe(200);
    expect(await refused.text(), "the form must say that the sign-in was refused").toContain('id="login_error"');

    await shared.wpAdminLoginViaOidc(
      page,
      shared.env.wpBaseUrl,
      shared.env.adminUsername,
      shared.env.adminPassword
    );

    await gotoOnion(
      page,
      shared.wpPluginsScreenUrl("?plugin_status=mustuse"),
      { waitUntil: "domcontentloaded", timeout: resolveTimeout(60_000) }
    );

    await expect(
      page.locator("#the-list"),
      "the Must-Use plugins screen must list the sign-in log mu-plugin under the Plugin Name its header declares: without it a wrong password leaves no line that names the account"
    ).toContainText("Infinito.Nexus Sign-in Log", {
      timeout: resolveTimeout(30_000),
    });
  } finally {
    await page.close().catch(() => {});
    await context.close().catch(() => {});
  }
});
