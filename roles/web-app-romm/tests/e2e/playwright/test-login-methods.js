const { test, expect } = require("@playwright/test");

const { skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");

exports.register = function (shared) {
  const native = process.env.LOGIN_METHOD_NATIVE_ENABLED === "true";

  test("login: the sign-in goes straight to Keycloak while the password form is off", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    test.skip(native, "LOGIN_METHOD_NATIVE_ENABLED=true offers the password form");
    await shared.openKeycloak(page);
  });

  test("login: the break-glass account signs in while Keycloak is out of the way", async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    await shared.signInWithBreakglass(page);
    const me = await (await shared.api(page, "GET", "/users/me")).json();
    expect(me.role, "the break-glass account must be able to repair RomM").toBe("admin");
  });

  test("login: the platform administrator signs in with the password form without sso", async ({ page }) => {
    skipUnlessServiceDisabled("sso");
    await shared.signIn(page, shared.administrator);
    const me = await (await shared.api(page, "GET", "/users/me")).json();
    expect(me.role).toBe("admin");
  });
};
