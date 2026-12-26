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
    await expect
      .poll(() => page.frames().some((frame) => frame !== page.mainFrame() && frame.url().startsWith(origin)), {
        message: `${target.id}: the dashboard must frame ${target.url}`,
        timeout: resolveTimeout(30_000),
      })
      .toBe(true);
    const frame = page.frames().find((entry) => entry !== page.mainFrame() && entry.url().startsWith(origin));
    await frame.waitForLoadState("load");
    await expect
      .poll(() => frame.evaluate(() => typeof window.initPlatformBar), {
        message: `${target.id}: the bar script must load inside the frame too`,
        timeout: resolveTimeout(15_000),
      })
      .toBe("function");
    expect(
      await frame.evaluate(() => document.getElementById("infinito-menu") === null),
      `${target.id}: inside the dashboard frame the bar stays hidden`,
    ).toBe(true);
  });
}

module.exports = { register };
