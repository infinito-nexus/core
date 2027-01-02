const { test, expect } = require("@playwright/test");
const { gotoOnion } = require("./personas");
const { resolveTimeout } = require("./timeouts");
const { FOLD_KEY, HOST, bar, env, openFirstTarget, openTarget, shownTarget } = require("./_bar");

function register() {
  test("guest: an application opened directly shows the bar with the entries of the definition", async ({ context }) => {
    const targets = env.targets.filter((entry) => !entry.folded);
    test.skip(targets.length === 0, "no deployed role starts with the bar open");
    let shown = 0;
    for (const target of targets) {
      const page = await context.newPage();
      if (!(await openTarget(page, target))) continue;
      shown += 1;
      const nav = page.locator(`${HOST} nav`);
      const landed = shownTarget(page, target);
      if (landed.folded) {
        const tab = page.locator(`${HOST} .tab`);
        await expect(tab, `${target.id}: the bar starts folded on the page of ${landed.id}`).toBeVisible();
        await tab.click();
        await page.evaluate((key) => localStorage.removeItem(key), FOLD_KEY);
      }
      await expect(nav, `${target.id}: the bar is a navigation landmark`).toBeVisible();
      await expect(nav, `${target.id}: the landmark is labelled`).toHaveAttribute("aria-label", /\S/);
      const height = await nav.evaluate((element) => element.getBoundingClientRect().height);
      expect(height, `${target.id}: the bar is 40 px high`).toBe(40);
      const legal = page.locator(`${HOST} .legal button`);
      if (env.legal) {
        await expect(legal, `${target.id}: the legal group stands in the bar`).toBeVisible();
      } else {
        await expect(legal, `${target.id}: no legal group without web-svc-legal`).toHaveCount(0);
      }
      if (env.dashboardUrl) {
        const home = page.locator(`${HOST} .wide .entry-home a`);
        const dashboardUrl = (landed.dashboard ?? env.dashboardUrl).replace(/\/+$/, "");
        await expect(home, `${target.id}: the home entry leads to the dashboard`).toHaveAttribute(
          "href",
          new RegExp(`^${dashboardUrl.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`),
        );
      }
      if (env.legal) {
        expect(env.privacyUrl, "web-svc-legal publishes the privacy notice").not.toBe("");
        await legal.click();
        const privacy = page.locator(`${HOST} .legal .entry-privacy a`);
        await expect(privacy, `${target.id}: the privacy entry is offered`).toBeVisible();
        const host = new URL(page.url()).hostname;
        await expect(privacy, `${target.id}: the privacy entry leads to this site's section`).toHaveAttribute(
          "href",
          new RegExp(`#${host.replace(/[\\.]/g, "\\$&")}$`),
        );
      }
    }
    expect(shown, "at least one deployed role has a start page that shows the bar").toBeGreaterThan(0);
  });

  test("guest: the browser asks again for the menu before it shows a stored one", async ({ page }) => {
    test.skip(!(await openFirstTarget(page)), "no deployed role starts with the bar open");
    const address = await page.locator('script[src*="/menu-"]').first().getAttribute("src");
    const answer = await page.request.get(new URL(address, page.url()).href);
    expect(answer.status()).toBe(200);
    expect(answer.headers()["cache-control"]).toBe("no-cache");
  });

  test("guest: the home entry opens the dashboard", async ({ page }) => {
    test.skip(!env.dashboardUrl, "web-app-dashboard is not deployed");
    test.skip(!(await openFirstTarget(page)), "no deployed role starts with the bar open");
    await page.locator(`${HOST} .wide .entry-home a`).click();
    await page.waitForURL((url) => url.href.startsWith(env.dashboardUrl), {
      timeout: resolveTimeout(30_000),
    });
  });

  test("guest: a role with services.menu off shows no bar", async ({ context }) => {
    test.skip(env.off.length === 0, "every deployed role has services.menu on");
    for (const target of env.off) {
      const page = await context.newPage();
      await gotoOnion(page, target.url);
      await page.waitForLoadState("load");
      if (shownTarget(page, target) !== target) continue;
      await expect(bar(page), `${target.id}: the bar must stay away`).toHaveCount(0);
    }
  });
}

module.exports = { register };
