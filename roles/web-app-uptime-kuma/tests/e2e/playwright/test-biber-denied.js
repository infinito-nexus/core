const { test, expect } = require("@playwright/test");
const { gotoOnion, normalizeBaseUrl, performKeycloakLoginForm, requireDotenvValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const baseUrl = normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL"));
const username = requireDotenvValue(process.env.BIBER_USERNAME, "BIBER_USERNAME");
const password = requireDotenvValue(process.env.BIBER_PASSWORD, "BIBER_PASSWORD");

test.use({ ignoreHTTPSErrors: true });

test("biber: signs in and is refused, because the group is missing", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  const callback = page.waitForResponse((response) => response.url().includes("/oauth2/callback"), {
    timeout: resolveTimeout(60_000),
  });
  await gotoOnion(page, `${baseUrl}/`);
  await performKeycloakLoginForm(page, username, password);
  expect((await callback).status(), "the gate refuses the account").toBe(403);

  const dashboard = await gotoOnion(page, `${baseUrl}/dashboard`);
  expect(dashboard.status(), "the gate still refuses the signed-in account").toBe(403);
});
