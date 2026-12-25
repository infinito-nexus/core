const { expect } = require("@playwright/test");
const { decodeDotenvJsonList, decodeDotenvQuotedValue, gotoOnion } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const FOLD_KEY = "infinito-menu-folded";
const HOST = "#infinito-menu";

const env = {
  targets: decodeDotenvJsonList(process.env.MENU_TARGET_ROLES_JSON, "MENU_TARGET_ROLES_JSON"),
  off: decodeDotenvJsonList(process.env.MENU_OFF_ROLES_JSON, "MENU_OFF_ROLES_JSON"),
  framed: decodeDotenvJsonList(process.env.MENU_FRAME_ROLES_JSON, "MENU_FRAME_ROLES_JSON"),
  dashboardUrl: decodeDotenvQuotedValue(process.env.MENU_DASHBOARD_URL || "").replace(/\/+$/, ""),
  legal: process.env.MENU_LEGAL_DEPLOYED === "true",
  privacyUrl: decodeDotenvQuotedValue(process.env.MENU_PRIVACY_URL || ""),
};

function bar(page) {
  return page.locator(HOST);
}

async function openTarget(page, target) {
  await page.addInitScript((key) => {
    if (!sessionStorage.getItem("menu-spec-cleared")) {
      localStorage.removeItem(key);
      sessionStorage.setItem("menu-spec-cleared", "1");
    }
  }, FOLD_KEY);
  await gotoOnion(page, target.url);
  await expect(bar(page), `${target.id}: the bar host must be on the page`).toBeAttached({
    timeout: resolveTimeout(30_000),
  });
}

module.exports = { FOLD_KEY, HOST, bar, env, openTarget };
