const { test } = require("@playwright/test");
const { runGuestFlow } = require("./personas");

test.use({ ignoreHTTPSErrors: true });

require("./test-mcp-guest").register();
require("./test-oidc-login");
require("./test-biber-denied");

test("guest: public-landing -> auth chain -> never authenticated", async ({ page }) => {
  await runGuestFlow(page);
});
