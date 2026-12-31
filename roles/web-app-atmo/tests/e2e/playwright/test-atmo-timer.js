const { test, expect } = require("@playwright/test");

const {
  assertUnauthenticatedLanding,
  decodeDotenvQuotedValue,
  gotoOnion,
  inAppLogout,
  performKeycloakLogin,
  requireDotenvValue,
} = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const CYCLE_WAIT = 300_000;

exports.register = function () {
  test("administrator: the timer in node-red lets atmo take in events, and nobody reads its secret there", async ({ page }) => {
    skipUnlessServiceEnabled("nodered");
    test.skip(process.env.TIMER_IN_NODERED !== "true", "TIMER_IN_NODERED is not true");
    test.setTimeout(resolveTimeout(CYCLE_WAIT + 120_000));
    const address = requireDotenvValue(process.env.NODERED_BASE_URL, "NODERED_BASE_URL").replace(/\/$/, "");
    const read = async (path) => {
      const answer = await page.request.get(`${address}${path}`, { timeout: resolveTimeout(30_000) });
      expect(answer.status(), `${path} answers`).toBe(200);
      return answer.text();
    };

    await gotoOnion(page, `${address}/`, { waitUntil: "domcontentloaded" });
    await performKeycloakLogin(
      page,
      requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME"),
      decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
      new URL(address).hostname,
    );
    await expect(page.getByRole("heading", { name: "Syncs", exact: true })).toBeVisible({ timeout: resolveTimeout(30_000) });

    await expect
      .poll(
        async () => {
          const { syncs } = JSON.parse(await read("/runs.json"));
          const { runs } = syncs.find(({ id }) => id === "atmo-timer");
          return runs.some(({ changes, errors }) => changes > 0 && errors === 0);
        },
        { timeout: resolveTimeout(CYCLE_WAIT), intervals: [resolveTimeout(10_000)], message: "a cycle of the timer succeeds" },
      )
      .toBe(true);
    expect(await read("/editor/flows"), "the flow holds no secret header").not.toMatch(/x-cron-secret/i);

    await page.locator("#infinito-menu").getByRole("button", { name: "Show the menu", exact: true }).click({ timeout: resolveTimeout(30_000) });
    await inAppLogout(page);
    await assertUnauthenticatedLanding(page, address);
  });
};
