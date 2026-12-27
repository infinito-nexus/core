const { expect } = require("@playwright/test");
const { decodeDotenvJsonList, decodeDotenvQuotedValue, gotoOnion } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const FOLD_KEY = "infinito-menu-folded";
const HOST = "#infinito-menu";

const env = {
  targets: decodeDotenvJsonList(process.env.MENU_TARGET_ROLES_JSON, "MENU_TARGET_ROLES_JSON"),
  landings: decodeDotenvJsonList(process.env.MENU_LANDING_ROLES_JSON, "MENU_LANDING_ROLES_JSON"),
  off: decodeDotenvJsonList(process.env.MENU_OFF_ROLES_JSON, "MENU_OFF_ROLES_JSON"),
  framed: decodeDotenvJsonList(process.env.MENU_FRAME_ROLES_JSON, "MENU_FRAME_ROLES_JSON"),
  dashboardUrl: decodeDotenvQuotedValue(process.env.MENU_DASHBOARD_URL || "").replace(/\/+$/, ""),
  legal: process.env.MENU_LEGAL_DEPLOYED === "true",
  privacyUrl: decodeDotenvQuotedValue(process.env.MENU_PRIVACY_URL || ""),
};

function bar(page) {
  return page.locator(HOST);
}

/**
 * Args:
 *   page: the Playwright page.
 *   target: an entry of MENU_TARGET_ROLES_JSON.
 *
 * Returns:
 *   Whether the role has an HTML start page, the only kind that can carry the
 *   bar; the page then shows it. An API or a file host refuses its root (404).
 */
async function openTarget(page, target) {
  await page.addInitScript((key) => {
    if (!sessionStorage.getItem("menu-spec-cleared")) {
      localStorage.removeItem(key);
      sessionStorage.setItem("menu-spec-cleared", "1");
    }
  }, FOLD_KEY);
  const response = await gotoOnion(page, target.url);
  if (response.status() === 404 || !response.headers()["content-type"]?.startsWith("text/html")) return false;
  await expect(bar(page), `${target.id}: the bar host must be on the page`).toBeAttached({
    timeout: resolveTimeout(30_000),
  });
  return true;
}

/**
 * Args:
 *   page: the Playwright page, after openTarget.
 *   target: the entry of MENU_TARGET_ROLES_JSON that was opened.
 *
 * Returns:
 *   The entry whose page is shown: a role behind the sign-in sends a guest on
 *   to the sign-in, and the bar there starts in the state of that role. An entry
 *   of MENU_LANDING_ROLES_JSON renders in another network and names its dashboard.
 */
function shownTarget(page, target) {
  const { hostname } = new URL(page.url());
  return [...env.targets, ...env.landings].find((entry) => new URL(entry.url).hostname === hostname) || target;
}

/**
 * Args:
 *   page: the Playwright page.
 *
 * Returns:
 *   Whether the page now shows a deployed role that starts with the bar open.
 */
async function openFirstTarget(page) {
  for (const target of env.targets.filter((entry) => !entry.folded)) {
    if ((await openTarget(page, target)) && !shownTarget(page, target).folded) return true;
  }
  return false;
}

module.exports = { FOLD_KEY, HOST, bar, env, openFirstTarget, openTarget, shownTarget };
