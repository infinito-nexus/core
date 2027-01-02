const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { runAdminFlow, runBiberFlow, runGuestFlow } = require("./personas");
const { withBiberInUserGroup } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("guest: public landing → never authenticated", async ({ page }) => {
  await runGuestFlow(page);
});

test("biber: app → conversations → universal logout", async ({ browser, page }) => {
  test.setTimeout(resolveTimeout(180_000)); // group change, Keycloak round-trip and logout
  await withBiberInUserGroup(browser, () =>
    runBiberFlow(page, {
      biberInteraction: async (surface) => {
        await expect(surface.getByRole("heading", { name: "All Conversations" })).toBeVisible();
      },
    }),
  );
});

test("administrator: app → new conversation dialogue → universal logout", async ({ page }) => {
  await runAdminFlow(page, {
    adminInteraction: async (surface) => {
      await surface.getByRole("button", { name: "Create new conversation" }).click();
      const create = surface.getByRole("button", { name: "Create Conversation", exact: true });
      await expect(create).toBeVisible();
      await surface.getByRole("button", { name: "Maybe Later" }).click();
      await expect(create).toBeHidden();
    },
  });
});

require("./test-conversation");
require("./test-rbac");
require("./test-source-offer");
