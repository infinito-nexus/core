const { test, expect } = require("@playwright/test");
const { apiFetchOnion, gotoOnion } = require("./personas");
const { skipUnlessServiceDisabled } = require("./service-gating");

exports.register = function (shared) {
  test("guest: public-landing → auth chain → never authenticated", async ({ page }) => {
    await shared.runGuestFlow(page);
  });

  test("guest: an open page never serves another page named in its query", async ({ page }) => {
    const statuses = {};
    for (const query of ["pagename=login", "%70agename=register", "+pagename=admin", "pagename[]=login"]) {
      const answer = await apiFetchOnion(page.request, `${shared.trimmedBaseUrl()}/community?${query}`, { method: "GET", maxRedirects: 0 });
      statuses[query] = answer.status();
    }
    expect([...new Set(Object.values(statuses))], JSON.stringify(statuses)).toEqual([403]);
  });

  test("guest: nobody can create an account", async ({ page }) => {
    skipUnlessServiceDisabled("sso");
    await gotoOnion(page, `${shared.trimmedBaseUrl()}/register`);
    await expect(page.locator("input[name='nickname']")).toHaveCount(0);
  });
};
