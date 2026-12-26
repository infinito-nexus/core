const { test } = require("@playwright/test");

test.use({ ignoreHTTPSErrors: true });

require("./test-bar-direct").register();
require("./test-bar-frame").register();
require("./test-bar-fold").register();
require("./test-bar-covers").register();
