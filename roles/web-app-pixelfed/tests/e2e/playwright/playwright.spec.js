// Pixelfed Playwright spec — orchestration only. Shared state, locator
// helpers, and the Keycloak email-swap setup live in `_shared.js`; each
// scenario is registered from its own `test-*.js` companion module so
// each test stays atomar and individually inspectable.

const { test } = require("@playwright/test");

const shared = require("./_shared");

test.use({
  ignoreHTTPSErrors: true,
});

test.beforeAll(shared.beforeAll);

test.beforeEach(shared.beforeEach);

test.afterAll(shared.afterAll);

require("./test-oidc-login-biber").register(shared);
require("./test-oidc-login-administrator").register(shared);
require("./test-rbac-admin-flag").register(shared);
require("./test-native-login-administrator").register(shared);
require("./test-login-methods").register(shared);
require("./test-guest-persona").register(shared);
require("./test-legal-entry").register();
require("./test-biber-persona").register(shared);
require("./test-administrator-persona").register(shared);
require("./test-seaweedfs");
require("./test-design").register(shared);
