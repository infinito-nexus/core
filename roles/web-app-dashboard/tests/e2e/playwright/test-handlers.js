const { test, expect } = require("./fixtures/onion-test");
const { resolveTimeout } = require("./timeouts");
const { expectNoCspViolations, gotoOnion, installCspViolationObserver } = require("./personas");

exports.register = function (shared) {
  test("dashboard menu calls, popups and image fallbacks run without inline handlers", async ({ page }) => {
    await installCspViolationObserver(page);
    await gotoOnion(page, "/");
    await shared.waitForDashboardReady(page);

    const inlineHandlers = await page.evaluate(() =>
      [...document.querySelectorAll("*")].flatMap((element) =>
        element
          .getAttributeNames()
          .filter((name) => name.startsWith("on"))
          .map((name) => `${element.tagName.toLowerCase()} ${name}`)
      )
    );
    expect(inlineHandlers, "the dashboard document MUST NOT carry inline event handlers").toEqual([]);

    await expect(
      page.locator("a:is([data-portui-onclick], [data-portui-popup]):not([role='link'])"),
      "a menu entry without a target MUST stay a link for assistive technology"
    ).toHaveCount(0);

    const popupEntry = page.locator("[data-portui-popup]").first();
    const menu = page.locator(".nav-item.dropdown, .nav-item.dropup").filter({ has: popupEntry }).first();
    await menu.locator("> .dropdown-toggle").click();
    await popupEntry.click();
    const popup = page.locator("#dynamicModal");
    await expect(popup, "a click on a popup entry MUST open the popup").toBeVisible({ timeout: resolveTimeout(30_000) });
    await popup.locator("[data-portui-close-modals]").click();
    await expect(popup, "the close button MUST close the popup").toBeHidden({ timeout: resolveTimeout(30_000) });

    await page.locator('nav.menu-header a[data-portui-onclick="toggleFullscreen()"]').click();
    await expect(page.locator("body"), "a click on Toggle MUST enter fullscreen").toHaveClass(/\bfullscreen\b/, {
      timeout: resolveTimeout(30_000),
    });

    const brokenIcon = await page.evaluate(() => {
      const holder = document.createElement("div");
      const image = document.createElement("img");
      const icon = document.createElement("i");
      image.setAttribute("data-portui-image-fallback", "");
      icon.style.display = "none";
      holder.append(image, icon);
      document.querySelector("main#main").append(holder);
      return new Promise((resolve) => {
        image.addEventListener("error", () => resolve([image.style.display, icon.style.display]));
        image.src = "/static/infinito-no-such-image.png";
      });
    });
    expect(brokenIcon, "a card image that fails MUST give way to its icon class").toEqual(["none", "inline-block"]);

    await expectNoCspViolations(page, null, "dashboard handlers");
  });
};
