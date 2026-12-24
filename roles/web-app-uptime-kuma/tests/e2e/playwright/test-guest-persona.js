const { test, expect } = require("@playwright/test");
const { runGuestFlow } = require("./personas");
const { isServiceEnabled } = require("./service-gating");

test.use({ ignoreHTTPSErrors: true });

test("guest: front page -> sign-in -> no monitor in sight", async ({ page }) => {
  await runGuestFlow(page);
  if (!isServiceEnabled("sso")) await expect(page.getByRole("button", { name: "Log in" })).toBeVisible();
  await expect(page.getByTestId("monitor-list")).toHaveCount(0);
});
