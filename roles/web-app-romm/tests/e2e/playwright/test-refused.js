const { test, expect } = require("@playwright/test");

const { performKeycloakLoginForm } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

exports.register = function (shared) {
  const { env } = shared;

  test("biber: a person without a RomM role sees the refusal and gets no session", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    await shared.openKeycloak(page);

    const refused = page.waitForResponse(
      (response) => response.url().startsWith(`${env.baseUrl}/api/oauth/openid`),
      { timeout: resolveTimeout(60_000) },
    );
    await performKeycloakLoginForm(page, shared.biber.username, shared.biber.password, { settle: false });
    expect((await refused).status(), "RomM must refuse a person without a role").toBe(403);

    await expect(page.locator("main h1")).toBeVisible({ timeout: resolveTimeout(30_000) });
    await expect(page.locator("main nav a").last(), "the refusal page must offer a way back").toBeVisible();

    const me = await shared.api(page, "GET", "/users/me");
    expect([401, 403], "a refused person must not hold a session").toContain(me.status());
    const library = await shared.api(page, "GET", "/roms");
    expect([401, 403], "a refused person must not read the library").toContain(library.status());
  });
};
