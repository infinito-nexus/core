const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");

const { installCspViolationObserver, gotoOnion } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");

const RBAC_ROLE_SEQUENCE = ["subscriber", "editor", "administrator"];

exports.register = function (shared) {
  for (const role of RBAC_ROLE_SEQUENCE) {
    test(`biber: membership in ${role} group grants WordPress ${role} role`, async ({
      browser,
    }) => {
      skipUnlessServiceEnabled("sso");
      test.skip(
        shared.env.multisiteEnabled,
        "WORDPRESS_MULTISITE_ENABLED=true; Single-Site RBAC scenarios run only when Multisite is disabled"
      );
      const groupPath = shared.rbacGroupPath({ role });
      let biberAddedToGroup = false;
      let biberEmail;

      const newCtx = async () => {
        const ctx = await browser.newContext({
          ignoreHTTPSErrors: true,
          viewport: { width: 1440, height: 1100 },
        });
        const p = await ctx.newPage();
        await installCspViolationObserver(p);
        return { ctx, page: p };
      };

      try {
        const adminKc = await newCtx();
        try {
          await gotoOnion(adminKc.page, `${shared.env.keycloakBaseUrl}/admin/master/console/`);
          await shared.fillKeycloakLoginForm(
            adminKc.page,
            shared.env.superAdminUsername,
            shared.env.superAdminPassword
          );
          await expect
            .poll(() => adminKc.page.url(), {
              timeout: resolveTimeout(60_000),
              message: "Expected to land in the Keycloak admin console",
            })
            .toContain("/admin/master/console/");
          const otherRoleGroups = shared.rbacRoleGroupPaths().filter((path) => path !== groupPath);
          const biberOtherRoleGroups = (
            await shared.keycloakUserGroupPaths(
              adminKc.page.context().request,
              shared.env.keycloakBaseUrl,
              shared.env.realmName,
              shared.env.biberUsername
            )
          ).filter((path) => otherRoleGroups.includes(path));
          for (const otherGroup of biberOtherRoleGroups) {
            await shared.keycloakRemoveUserFromGroupViaRest(
              adminKc.page.context().request,
              shared.env.keycloakBaseUrl,
              shared.env.realmName,
              shared.env.superAdminUsername,
              shared.env.superAdminPassword,
              otherGroup,
              shared.env.biberUsername
            );
          }
          biberAddedToGroup = await shared.keycloakAdminAddUserToGroup(
            adminKc.page,
            shared.env.keycloakBaseUrl,
            shared.env.realmName,
            groupPath,
            shared.env.biberUsername
          );
          biberEmail = shared.biberClaimedEmail(
            await shared.keycloakUserByName(
              adminKc.page.context().request,
              shared.env.keycloakBaseUrl,
              shared.env.realmName,
              shared.env.biberUsername
            )
          );
        } finally {
          await adminKc.ctx.close().catch(() => {});
        }

        const biberWp = await newCtx();
        try {
          await shared.wpAdminLoginViaOidc(
            biberWp.page,
            shared.env.wpBaseUrl,
            shared.env.biberUsername,
            shared.env.biberPassword
          );
        } finally {
          await biberWp.ctx.close().catch(() => {});
        }

        const wpAdmin = await newCtx();
        try {
          await shared.wpAdminLoginViaOidc(
            wpAdmin.page,
            shared.env.wpBaseUrl,
            shared.env.adminUsername,
            shared.env.adminPassword
          );
          await gotoOnion(wpAdmin.page, `${shared.env.wpBaseUrl}/wp-admin/users.php`, {
            waitUntil: "domcontentloaded",
          });
          const biberRow = wpAdmin.page
            .locator("tr")
            .filter({ hasText: new RegExp(shared.env.biberUsername, "i") })
            .first();
          await expect(
            biberRow,
            `Expected biber row to be visible on /wp-admin/users.php`
          ).toBeVisible({ timeout: resolveTimeout(30_000) });
          const rowText = (await biberRow.textContent()) || "";
          const expectedLabel = role.charAt(0).toUpperCase() + role.slice(1);
          expect(
            rowText.includes(expectedLabel),
            `biber's row on /wp-admin/users.php MUST show WordPress role "${expectedLabel}" after OIDC login; row text: ${rowText}`
          ).toBe(true);
          const emailCell = biberRow.locator("td.column-email");
          await expect(
            emailCell,
            `biber's row on /wp-admin/users.php MUST NOT show the literal "email" instead of the Keycloak email`
          ).not.toHaveText(/^\s*email\s*$/i);
          await expect(
            emailCell,
            `biber's row on /wp-admin/users.php MUST show the address of biber's Keycloak email claim "${biberEmail}"`
          ).toHaveText(biberEmail, { timeout: resolveTimeout(30_000) });
        } finally {
          await wpAdmin.ctx.close().catch(() => {});
        }
      } finally {
        if (biberAddedToGroup) {
          try {
            const reqCtx = await browser.newContext({ ignoreHTTPSErrors: true });
            try {
              await shared.keycloakRemoveUserFromGroupViaRest(
                reqCtx.request,
                shared.env.keycloakBaseUrl,
                shared.env.realmName,
                shared.env.superAdminUsername,
                shared.env.superAdminPassword,
                groupPath,
                shared.env.biberUsername
              );
            } finally {
              await reqCtx.close().catch(() => {});
            }
          } catch (err) {
            console.warn(`Cleanup removal of biber from ${groupPath} failed: ${err}`);
          }
        }
      }
    });
  }
};
