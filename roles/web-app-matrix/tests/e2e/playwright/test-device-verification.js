const { expect, test } = require("./onion-test");

exports.register = function (shared) {
  test("administrator: matrix element confirms a second device with the recovery key", async ({ page, browser }) => {
    test.skip(!shared.forceVerification, "ELEMENT_FORCE_VERIFICATION is not true");
    shared.skipUnlessServiceDisabled("sso");
    const { adminUsername, adminPassword } = shared.env;
    await shared.signInViaElementPassword(page, adminUsername, adminPassword, "administrator first device");
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      const secondDevice = await context.newPage();
      const confirmedWith = await shared.signInViaElementPassword(secondDevice, adminUsername, adminPassword, "administrator second device");
      expect(confirmedWith, "the recovery key must confirm the second device").toBe("recovery-key");
    } finally {
      await context.close();
    }
  });
};
