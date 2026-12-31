const { test, expect } = require("@playwright/test");
const { apiGetOnion, runGuestFlow } = require("./personas");
const { resolveTimeout } = require("./timeouts");
const { env, PRESENTATIONS } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("guest: public-landing -> auth chain -> never authenticated", async ({ page }) => {
  await runGuestFlow(page);

  const answer = await apiGetOnion(page.request, `${env.appBaseUrl}${PRESENTATIONS}/all`, {
    failOnStatusCode: false,
    maxRedirects: 0,
    timeout: resolveTimeout(30_000),
  });
  expect(answer.status(), "a guest must not get a list of presentations").not.toBe(200);
});
