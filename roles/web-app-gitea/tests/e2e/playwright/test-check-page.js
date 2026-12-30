const { test, expect } = require("@playwright/test");

const {
  assertUnauthenticatedLanding,
  decodeDotenvQuotedValue,
  gotoOnion,
  inAppLogout,
} = require("./personas");
const { resolveTimeout } = require("./timeouts");

const PAGE = "/explore/repos";
const ORIGIN = "https://search.example/";
const DECLARED_COOKIE = /anubis-(cookie-verification|auth)-/;
const TABS = 20;

exports.register = function (shared) {
  const base = shared.env.gitEaBaseUrl.replace(/\/$/, "");
  const path = (url) => new URL(url, base).pathname;
  const skipWithoutCheckPage = () =>
    test.skip(!shared.checkPage, "the inventory puts no check page before the pages for people");

  test("visitor: the check page lets a browser through to the page it asked for", async ({ page }) => {
    skipWithoutCheckPage();
    const visited = [];
    page.on("framenavigated", (frame) => visited.push(path(frame.url())));

    await gotoOnion(page, `${base}${PAGE}`, { referer: ORIGIN });
    await expect(page.locator("#navbar")).toBeVisible({ timeout: resolveTimeout(60_000) });

    expect(path(page.url())).toBe(PAGE);
    expect(visited, "a visitor without a pass must meet the check page first").toContain(shared.checkPage);
    const cookies = (await page.context().cookies()).map((cookie) => cookie.name);
    expect(
      cookies.filter((name) => name.includes("anubis") && !DECLARED_COOKIE.test(name)),
      "the check page keeps nothing but its number and its pass, not where the visitor came from",
    ).toEqual([]);
  });

  test("signed-in person: no page leads over the check page", async ({ page }) => {
    skipWithoutCheckPage();
    await shared.signIn(
      page,
      decodeDotenvQuotedValue(process.env.ADMIN_USERNAME),
      decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
    );
    const visited = [];
    page.on("request", (request) => visited.push(path(request.url())));

    for (const target of [PAGE, "/explore/users", PAGE]) {
      const response = await gotoOnion(page, `${base}${target}`);
      expect(response?.status(), `${target} must open at once`).toBe(200);
    }
    expect(visited).not.toContain(shared.checkPage);

    await inAppLogout(page);
    await assertUnauthenticatedLanding(page, base);
  });

  test.describe("without JavaScript", () => {
    test.use({ javaScriptEnabled: false });

    test("visitor: the check page names a way to sign in that a keyboard reaches", async ({ page }) => {
      skipWithoutCheckPage();
      await gotoOnion(page, `${base}${PAGE}`);
      expect(path(page.url())).toBe(shared.checkPage);
      await expect(page.getByRole("heading", { level: 1 }), "a screen reader finds one title").toHaveCount(1);
      await expect(page.locator("html"), "a screen reader knows the language").toHaveAttribute("lang", /^[a-z]{2}/);
      await expect(page.locator("img:not([alt])"), "every picture has a text").toHaveCount(0);

      const signIn = page.getByRole("link").and(page.locator('a[href^="/user/login"]'));
      await expect(signIn).toBeVisible();
      for (let tab = 0; tab < TABS && !(await signIn.evaluate((link) => link === document.activeElement)); tab += 1) {
        await page.keyboard.press("Tab");
      }
      await expect(signIn).toBeFocused();
      await page.keyboard.press("Enter");

      await expect(page.locator("#user_name")).toBeVisible({ timeout: resolveTimeout(60_000) });
      expect(new URL(page.url()).searchParams.get("redirect_to"), "the sign-in leads back").toBe(PAGE);
    });
  });
};
