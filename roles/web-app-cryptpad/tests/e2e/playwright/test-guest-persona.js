const { test } = require("@playwright/test");
const { runGuestFlow } = require("./personas");

test("guest: public landing or sign-in, never a signed-in page", async ({ page }) => {
  await runGuestFlow(page);
});
