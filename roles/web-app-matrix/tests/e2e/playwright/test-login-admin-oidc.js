const { test, expect } = require("./onion-test");

exports.register = function (shared) {
  test("administrator: matrix element OIDC login and logout", async ({ page }) => {
    shared.skipUnlessServiceEnabled("sso");
    const { adminUsername, adminPassword, matrixServerName } = shared.env;
    const diagnostics = shared.attachDiagnostics(page);
    await shared.signInViaElementOidc(page, adminUsername, adminPassword, "administrator");
    expect(
      await page.evaluate(() => localStorage.getItem("mx_user_id")),
      "the OIDC login MUST open the account the deploy registered, not a second one with a number behind the name",
    ).toBe(`@${adminUsername.toLowerCase()}:${matrixServerName}`);
    await shared.expectNoCspViolations(page, diagnostics, "matrix element administrator OIDC");
  });
};
