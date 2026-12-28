const { test, expect } = require("@playwright/test");
const { forgetSessions } = require("./personas/consent");

const shared = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test.beforeEach(async ({ page }) => {
  expect(shared.env.appBaseUrl, "APP_BASE_URL must be set").toBeTruthy();
  expect(shared.env.canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  expect(shared.env.accessToken, "NOD_ACCESS_TOKEN must be set").toBeTruthy();
  expect(shared.env.ownerUsername, "NOD_OWNER_USERNAME must be set").toBeTruthy();
  await forgetSessions(page.context());
});

require("./test-guest").register(shared);
require("./test-owner").register(shared);
require("./test-n8n").register(shared);
