const { test, expect } = require("@playwright/test");
const { expectNoCspViolations, gotoOnion, installCspViolationObserver, runAdminFlow } = require("./personas");
const { resolveTimeout } = require("./timeouts");
const { env, EDITOR, lockIsOpen, saveUnchanged, showSignOut } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("administrator: runs -> editor as the lock allows -> logout", async ({ page }) => {
  test.setTimeout(resolveTimeout(240_000)); // slowest step: the Keycloak round trip
  await installCspViolationObserver(page);
  await runAdminFlow(page, {
    adminInteraction: async (visited) => {
      await expect(visited.locator("#state"), "the page must have read the runs").not.toHaveText(/Loading|cannot be read/);
      const link = visited.getByRole("link", { name: "Open the editor", exact: true });

      if (!lockIsOpen()) {
        await expect(visited.locator("#lock")).toContainText("locked");
        await expect(link, "a locked instance must not offer the editor").toHaveCount(0);
        const response = await gotoOnion(visited, `${env.appBaseUrl}${EDITOR}`, { waitUntil: "domcontentloaded" });
        expect(response.status(), "the editor must be off while the lock is closed").toBe(404);
        await gotoOnion(visited, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
        expect(await saveUnchanged(visited), "not even the administrator saves flows while the lock is closed").toBe(401);
        await showSignOut(visited);
        return;
      }

      await link.click();
      const deploy = visited.locator("#red-ui-header-button-deploy");
      await expect(deploy, "the editor must load").toBeVisible({ timeout: resolveTimeout(60_000) });
      await expectNoCspViolations(visited, { cspRelated: [] }, "editor");
      expect(await saveUnchanged(visited), "the administrator saves flows while the lock is open").toBe(200);
      await gotoOnion(visited, `${env.appBaseUrl}/`, { waitUntil: "domcontentloaded" });
      await showSignOut(visited);
    },
  });
});
