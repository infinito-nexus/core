const { test } = require("@playwright/test");

const shared = require("./_shared");

test.use({
  ignoreHTTPSErrors: true,
});

test.beforeEach(shared.beforeEach);

require("./test-guest").register(shared);
require("./test-mcp-guest").register();
require("./test-login-native-administrator").register(shared);
require("./test-login-methods").register(shared);
require("./test-rbac-administrator").register(shared);
require("./test-design").register(shared);
require("./test-legal-entry").register(shared);
