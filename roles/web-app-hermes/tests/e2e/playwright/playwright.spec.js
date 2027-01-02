const { test } = require("@playwright/test");

const shared = require("./_shared");

test.use({
  ignoreHTTPSErrors: true,
});

test.beforeEach(shared.beforeEach);

require("./test-guest").register(shared);
require("./test-dashboard").register(shared);
require("./test-mcp").register(shared);
require("./test-administrator-persona").register(shared);
require("./test-oidc-login").register(shared);
require("./test-design").register(shared);
require("./test-legal-entry").register(shared);
