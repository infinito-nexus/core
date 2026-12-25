const { test, expect } = require("@playwright/test");
const { FOLD_KEY, HOST, env, openTarget } = require("./_bar");

function register() {
  test("guest: folding and opening the bar survives a reload", async ({ page }) => {
    const [target] = env.targets.filter((entry) => !entry.folded);
    test.skip(!target, "no deployed role starts with the bar open");
    await openTarget(page, target);
    const nav = page.locator(`${HOST} nav`);
    const tab = page.locator(`${HOST} .tab`);

    await page.locator(`${HOST} .fold`).click();
    await expect(nav, "one click folds the bar").toBeHidden();
    await expect(tab, "the folded bar leaves a tab").toBeVisible();
    expect(await page.evaluate((key) => localStorage.getItem(key), FOLD_KEY)).toBe("1");

    await page.reload();
    await expect(tab, "the folded state survives a reload").toBeVisible();
    await expect(nav).toBeHidden();

    await tab.click();
    await expect(nav, "one click opens the bar again").toBeVisible();
    await page.reload();
    await expect(nav, "the open state survives a reload").toBeVisible();
    await expect(tab).toBeHidden();
  });
}

module.exports = { register };
