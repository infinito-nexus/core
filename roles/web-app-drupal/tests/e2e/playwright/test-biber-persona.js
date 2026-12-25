const { test } = require("@playwright/test");
const { runBiberFlow } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");

test.use({ ignoreHTTPSErrors: true });

test("biber: app → universal logout", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  await runBiberFlow(page);
});
