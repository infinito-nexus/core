const { test } = require("@playwright/test");

test.use({
  ignoreHTTPSErrors: true,
  launchOptions: async ({ launchOptions }, use) => {
    await use({ ...launchOptions, args: (launchOptions.args ?? []).concat("--ignore-certificate-errors") });
  },
});

require("./test-guest-persona");
require("./test-biber-persona");
require("./test-administrator-persona");
require("./test-shared-document");
require("./test-upload");
require("./test-registration");
require("./test-checkup");
