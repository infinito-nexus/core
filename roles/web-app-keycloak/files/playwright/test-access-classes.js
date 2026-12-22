const { test, expect } = require("@playwright/test");
const { gotoOnion, normalizeBaseUrl, requireDotenvValue } = require("./personas");

const appBaseUrl = normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL"));
const expected = requireDotenvValue(process.env.ACCESS_ADMIN_EXPECTED, "ACCESS_ADMIN_EXPECTED");

function register() {
  test("the admin route answers as the access class of the runner source demands", async ({ page }) => {
    const response = await gotoOnion(page, `${appBaseUrl}/admin/`);
    expect(response, "Expected a response for /admin/").toBeTruthy();
    if (expected === "allowed") {
      expect(response.status(), "Expected the admin route to admit this runner").not.toBe(403);
      await expect(page).toHaveURL(/\/admin\/|\/realms\/master\/protocol\/openid-connect\/auth/);
      return;
    }
    expect(expected, "ACCESS_ADMIN_EXPECTED must be allowed or refused").toBe("refused");
    expect(response.status(), "Expected the IP refusal of the admin route").toBe(403);
    expect(response.headers()["location"], "Expected no redirect from the IP refusal").toBeUndefined();
    await expect(page.locator("main h1")).toBeVisible();
    await expect(page.locator("a[href*='access']"), "Expected no access-request link on the IP refusal").toHaveCount(0);
  });
}

module.exports = { register };
