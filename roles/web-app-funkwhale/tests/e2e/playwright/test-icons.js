const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");

const { gotoOnion } = require("./personas");
const { appBaseUrl } = require("./funkwhale-session");

const ICON_API = /(^|\.)(iconify\.design|unisvg\.com|simplesvg\.com)$/;

test("the interface draws its icons without asking a foreign host", async ({ page }) => {
  const foreign = [];
  page.on("request", (request) => {
    const { hostname } = new URL(request.url());
    if (ICON_API.test(hostname)) foreign.push(request.url());
  });

  await gotoOnion(page, `${appBaseUrl}/`, { waitUntil: "domcontentloaded" });

  await expect(
    page.locator("svg.iconify path").first(),
    "the icon data of the role must reach the interface",
  ).toBeAttached({ timeout: resolveTimeout(60_000) });
  const arrow = await page.evaluate(() => {
    const element = document.createElement("span");
    element.className = "iconify logical-next";
    document.body.append(element);
    return getComputedStyle(element).maskImage;
  });
  expect(arrow, "the arrow of the style sheet must come from the icons of the role").toContain("/iconify/arrow/next/ltr.svg");
  expect(foreign, "every icon must come from this server").toEqual([]);
});
