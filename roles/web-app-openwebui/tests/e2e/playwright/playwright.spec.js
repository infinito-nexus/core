const { test } = require("@playwright/test");

const shared = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test.beforeEach(shared.beforeEach);

require("./test-csp").register(shared);
require("./test-admin-oidc-login").register(shared);
require("./test-biber-oidc-login").register(shared);
require("./test-oidc-profile-sync").register(shared);
require("./test-admin-native-login").register(shared);
require("./test-login-methods").register(shared);
require("./test-admin-ldap-login").register(shared);
require("./test-biber-ldap-login").register(shared);
require("./test-guest-persona").register(shared);
require("./test-litellm-chat").register(shared);
require("./test-system-one-router").register(shared);
require("./test-mcp-servers").register(shared);
require("./test-mcp-bridge").register(shared);
require("./test-mcp-non-member").register(shared);
require("./test-mcp-grant-via-lam").register(shared);
require("./test-mcp-audit-tool-call").register(shared);
require("./test-agent-broker").register(shared);
require("./test-design").register(shared);
require("./test-menu-room").register(shared);
require("./test-seaweedfs");
