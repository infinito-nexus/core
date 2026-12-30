const { test } = require("./onion-test");
const { skipUnlessServiceEnabled } = require("./service-gating");

test.use({ ignoreHTTPSErrors: true });

test.beforeEach(() => {
  skipUnlessServiceEnabled("matterbridge");
  skipUnlessServiceEnabled("matrix");
  skipUnlessServiceEnabled("mattermost");
});

require("./test-bridge");
