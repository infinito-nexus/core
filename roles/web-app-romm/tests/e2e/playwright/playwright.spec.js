const { test } = require("@playwright/test");

const shared = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

require("./test-play-a-game").register(shared);
require("./test-read-only-library").register(shared);
require("./test-refused").register(shared);
require("./test-login-methods").register(shared);
require("./test-closed-calls").register(shared);
require("./test-guest-persona").register();
require("./test-administrator-persona").register(shared);
require("./test-design").register(shared);
