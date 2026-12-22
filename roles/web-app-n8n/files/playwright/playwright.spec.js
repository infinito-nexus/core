const { test } = require("@playwright/test");

const shared = require("./_shared");

test.use({
  ignoreHTTPSErrors: true,
});

test.beforeEach(shared.beforeEach);

require("./test-baseline").register(shared);
require("./test-csp-headers").register(shared);
require("./test-design").register(shared);
require("./test-login-administrator").register(shared);
require("./test-login-biber").register(shared);
require("./test-forged-identity").register(shared);
require("./test-guest-persona").register(shared);
require("./test-litellm-gateway").register(shared);
require("./test-mcp-guest").register(shared);
require("./test-sellbird-bridge").register(shared);
