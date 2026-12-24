const { test, expect } = require("./fixtures/onion-test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");

const SIMPLE_ICON_URL = /^https?:\/\/icon\.[^/]+\/[^/]+\.svg$/;

/**
 * Args:
 *   icon: the tag name and `src` of the element a card shows as its icon.
 *
 * Returns:
 *   Whether it is a Simple Icons logo: the SVG port-ui inlines from the copy
 *   it downloaded, or an image the browser loads from icon.<DOMAIN>.
 */
function isSimpleIcon({ tag, src }) {
  return tag === "svg" || (tag === "img" && SIMPLE_ICON_URL.test(src));
}

/**
 * Args:
 *   page: a page showing the dashboard.
 *
 * Returns:
 *   The tag name and `src` of every icon visible on a card.
 */
async function shownIcons(page) {
  return page
    .locator("[data-portui-card] .card-img-top")
    .locator("svg:visible, img:visible, i:visible")
    .evaluateAll((icons) => icons.map((icon) => ({ tag: icon.tagName.toLowerCase(), src: icon.getAttribute("src") })));
}

exports.register = function (shared) {
  test("dashboard cards show the Simple Icons logo when enabled, and a Font Awesome icon otherwise", async ({ page }) => {
    await gotoOnion(page,"/");
    await shared.waitForDashboardReady(page);

    await expect(
      page.locator(".card-img-top").first(),
      "Expected at least one dashboard card with a rendered icon"
    ).toBeVisible({ timeout: resolveTimeout(60_000) });

    // Regression guard for the original bug: no card may still reference the
    // internal Docker bridge IP that the buggy DASHBOARD_SIMPLEICONS_SYNC_URL_BASE
    // used to be rendered with.
    await expect(
      page.locator(".card-img-top img[src*='172.17.0.1']"),
      "No card icon may point at the internal Docker bridge IP"
    ).toHaveCount(0);

    const data = await shared.dashboardData(page);
    const cardIds = data ? data.cards.map((card) => card.key).filter(Boolean) : [];
    expect(cardIds.length, "Expected the dashboard data to list at least one application card").toBeGreaterThan(0);

    if (shared.isServiceEnabled("simpleicons")) {
      await shared.revealCard(page, "web-app-keycloak");
      await expect
        .poll(async () => (await shownIcons(page)).some(isSimpleIcon), {
          timeout: resolveTimeout(60_000),
          message: "Expected at least one card to show a Simple Icons logo, inlined as SVG or loaded from icon.<DOMAIN>",
        })
        .toBe(true);
    } else {
      await shared.revealCard(page, cardIds[0]);
      await expect(
        page.locator("[data-portui-card] .card-img-top i[class*='fa']:visible").first(),
        "Expected card icons to fall back to a Font Awesome icon when the Simple Icons service is disabled"
      ).toBeVisible({ timeout: resolveTimeout(60_000) });
    }
  });
};
