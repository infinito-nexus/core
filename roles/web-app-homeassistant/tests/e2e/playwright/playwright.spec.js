const { test } = require("@playwright/test");

const shared = require("./_shared");

test.use({
  ignoreHTTPSErrors: true,
});

test.beforeEach(shared.beforeEach);

require("./test-guest").register(shared);
require("./test-design").register(shared);
require("./test-mcp-guest").register(shared);
require("./test-ldap-login").register(shared);
require("./test-legal-entry").register();
