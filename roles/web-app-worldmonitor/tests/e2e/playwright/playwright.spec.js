const { test, expect } = require("@playwright/test");
const { forgetSessions } = require("./personas/consent");

const shared = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test.beforeEach(async ({ page }) => {
  expect(shared.env.appBaseUrl, "APP_BASE_URL must be set").toBeTruthy();
  expect(shared.env.canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  await forgetSessions(page.context());
});

require("./test-guest").register(shared);
require("./test-oidc-login").register(shared);
require("./test-live-updates").register(shared);
require("./test-isolation").register(shared);
require("./test-legal-entry").register(shared);
