const { test, expect } = require("@playwright/test");
const { gotoOnion } = require("./personas");
const { resolveTimeout } = require("./timeouts");
const { env } = require("./_bar");

function register() {
  test("guest: the same application inside the dashboard frame shows no bar", async ({ page }) => {
    test.skip(!env.dashboardUrl, "web-app-dashboard is not deployed");
    const target = env.targets.find((entry) => env.framed.includes(entry.id));
    test.skip(!target, "no deployed role with the bar on is framed by the dashboard");
    const origin = new URL(target.url).origin;
    await gotoOnion(page, `${env.dashboardUrl}/?iframe=${encodeURIComponent(target.url)}`);
    const holder = page.locator(`#main iframe[src^="${origin}"]`);
    await expect(holder, `${target.id}: the dashboard must frame ${target.url}`).toHaveCount(1, {
      timeout: resolveTimeout(30_000),
    });
    const frame = await (await holder.elementHandle()).contentFrame();
    await expect(async () => {
      expect(
        await frame.evaluate(() => typeof window.initPlatformBar),
        `${target.id}: the bar script must load inside the frame too`,
      ).toBe("function");
    }).toPass({ timeout: resolveTimeout(30_000) });
    const hosts = [...env.targets, ...env.landings].map((entry) => new URL(entry.url).hostname);
    expect(hosts, `${target.id}: the frame shows a page of a deployed role`).toContain(new URL(frame.url()).hostname);
    expect(
      await frame.evaluate(() => document.getElementById("infinito-menu") === null),
      `${target.id}: inside the dashboard frame the bar stays hidden`,
    ).toBe(true);
  });
}

module.exports = { register };
