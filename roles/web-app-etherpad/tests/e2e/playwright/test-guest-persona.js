const { test } = require("@playwright/test");
const { runGuestFlow } = require("./personas");

test.use({ ignoreHTTPSErrors: true });

test("guest: start page -> sign-in, never signed in", async ({ page }) => {
  await runGuestFlow(page);
});
