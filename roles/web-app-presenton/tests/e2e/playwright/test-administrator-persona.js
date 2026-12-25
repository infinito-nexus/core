const { test, expect } = require("@playwright/test");
const { gotoOnion, runAdminFlow } = require("./personas");
const { resolveTimeout } = require("./timeouts");
const { env } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("administrator: app -> user administration -> universal logout", async ({ page }) => {
  test.setTimeout(resolveTimeout(240_000)); // slowest step: the Keycloak round trip
  await runAdminFlow(page, {
    adminInteraction: async (interactivePage) => {
      await gotoOnion(interactivePage, `${env.appBaseUrl}/settings`, { waitUntil: "domcontentloaded" });
      await interactivePage.getByRole("button", { name: "Admin", exact: true }).click();
      await expect(
        interactivePage.getByText(env.adminUsername, { exact: true }).first(),
        "only Presenton's administrator sees the list of accounts",
      ).toBeVisible({ timeout: resolveTimeout(30_000) });
    },
  });
});
