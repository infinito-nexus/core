const { test, expect } = require("@playwright/test");
const { gotoOnion } = require("./personas");
const { ACTION, base, withSession } = require("./drupal-session");

const PHONE = { width: 390, height: 844 };

test("guest: opens the menu on a phone and reaches the sign-in page", async ({ browser }) => {
  await withSession(browser, async (page) => {
    await page.setViewportSize(PHONE);
    await gotoOnion(page, `${base}/`);
    const signIn = page.getByRole("link", { name: "Log in" });
    await expect(signIn, "the closed menu must hide the link").toBeHidden(ACTION);
    await page.getByRole("button", { name: "Main Menu" }).click(ACTION);
    await signIn.click(ACTION);
    await expect(page.getByRole("heading", { name: "Log in" })).toBeVisible(ACTION);
  });
});
