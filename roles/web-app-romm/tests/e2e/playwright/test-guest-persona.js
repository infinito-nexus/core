const { test } = require("@playwright/test");

const { runGuestFlow } = require("./personas");

exports.register = function () {
  test("guest: an anonymous visitor never reaches the library", async ({ page }) => {
    await runGuestFlow(page);
  });
};
