const { expect } = require("@playwright/test");
const { normalizeBaseUrl, requireDotenvValue, runAdminFlow } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const base = normalizeBaseUrl(
  requireDotenvValue(
    process.env.OPENPROJECT_BASE_URL || process.env.APP_BASE_URL,
    "OPENPROJECT_BASE_URL or APP_BASE_URL"
  )
).replace(/\/$/, "");
const adminUsername = requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME");

/**
 * Close the language dialog and skip the guided tour OpenProject shows on a first login.
 *
 * @param {import('@playwright/test').Page} page authenticated browser page
 */
async function skipOnboardingTour(page) {
  if (!new URL(page.url()).searchParams.has("first_time_user")) return;
  const languageDialog = page.locator(".spot-modal-overlay_active").first();
  const skip = page.locator(".enjoyhint_skip_btn").first();
  const visibleWithin = (locator) =>
    locator
      .waitFor({ state: "visible", timeout: resolveTimeout(15_000) })
      .then(() => true)
      .catch(() => false);
  if (!(await visibleWithin(languageDialog.or(skip).first()))) return;
  if (await languageDialog.isVisible().catch(() => false)) {
    await page
      .locator("[data-tour-selector='modal-close-button']")
      .first()
      .click({ timeout: resolveTimeout(10_000) });
    await expect(
      languageDialog,
      "closing the first-login language dialog must remove its overlay, which otherwise swallows every click on the page",
    ).toBeHidden({ timeout: resolveTimeout(10_000) });
    if (!(await visibleWithin(skip))) return;
  }
  await skip.click({ timeout: resolveTimeout(10_000) });
  await expect(
    page.locator(".enjoyhint"),
    "skipping the first-login onboarding tour must remove its overlay, which otherwise swallows every click on the page",
  ).toBeHidden({ timeout: resolveTimeout(10_000) });
}

/**
 * Click into an OpenProject management surface.
 *
 * @param {import('@playwright/test').Page} page authenticated browser page
 */
async function openManagementSurface(page) {
  await skipOnboardingTour(page);
  const link = page
    .getByRole("link", { name: /^(projects|work packages|admin)$/i })
    .first();
  if (!(await link.isVisible().catch(() => false))) return;
  await link.click({ timeout: resolveTimeout(30_000) }).catch(() => {});
  await page
    .waitForLoadState("domcontentloaded", { timeout: resolveTimeout(30_000) })
    .catch(() => {});
  await expect(page.locator("body")).toContainText(
    /project|work package|backlog|openproject/i,
    { timeout: resolveTimeout(30_000) },
  );
}

/**
 * Run `assertions` against a live administrator session.
 *
 * `runAdminFlow` is a whole journey and ends in `inAppLogout` plus
 * `assertUnauthenticatedLanding`, so anything placed AFTER it talks to the app
 * anonymously -- an `/api/v3` read then answers 302 (oauth2-proxy gate) or 401
 * (native session). The `adminInteraction` seam is the only point at which the
 * session is established, which is why the assertions run from inside it; the
 * surface it opens first is also what makes the logout control reachable.
 *
 * @param {import('@playwright/test').Page} page browser page to authenticate
 * @param {(page: import('@playwright/test').Page) => Promise<void>} assertions
 *   role-specific checks, run while the administrator session is live
 */
async function withAdminSession(page, assertions) {
  await runAdminFlow(page, {
    adminInteraction: async (interactivePage) => {
      await openManagementSurface(interactivePage);
      await assertions(interactivePage);
    },
  });
}

module.exports = { adminUsername, base, openManagementSurface, withAdminSession };
