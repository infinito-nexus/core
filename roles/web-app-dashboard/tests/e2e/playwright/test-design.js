const { test, expect } = require("./fixtures/onion-test");

const {
  assertDesignTokens,
  assertLightAndDark,
  assertReadable,
  assertToken,
  captureDesignGallery,
  galleryEnabled,
} = require("./design");
const { decodeDotenvQuotedValue, gotoOnion } = require("./personas");
const { isServiceEnabled, skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const TILES = ".portui-main > :not([hidden]) .card";
const PLAIN_TILE = ".portui-main > :not([hidden], .portui-big) .card";
const BIG_TILE = ".portui-main > .portui-big:not([hidden]) .card";
const TITLE = { selector: ".card-title", property: "color" };
const FOCUS_RING = { selector: "a:focus-visible", property: "outline-color" };
const PRIMARIES = [
  { primary: "#001f3f", active: "#000d20", on: "255, 255, 255" },
  { primary: "#f42525", active: "#ff6458", on: "0, 0, 0" },
  { primary: "#5c7a8a", active: "#7392a2", on: "0, 0, 0" },
];

function baseUrl() {
  return decodeDotenvQuotedValue(process.env.APP_BASE_URL).replace(/\/$/, "");
}

/**
 * Args:
 *   cards: the tiles to read.
 *
 * Returns:
 *   per visible icon its tile, its tag and how it is drawn and has to be drawn:
 *   a font or inline icon in the tile's colour, a logo picture as light as the
 *   tile's text.
 */
function iconsOf(cards) {
  return cards.flatMap((card) => {
    const probe = card.appendChild(document.createElement("span"));
    const light = getComputedStyle(probe).color.match(/[\d.]+/g).slice(0, 3).every((channel) => Number(channel) > 127);
    probe.style.color = "var(--dashboard-icon)";
    const tone = getComputedStyle(probe).color;
    probe.remove();
    return [...card.querySelectorAll(".card-img-top :is(svg, i, img[src$='.svg'])")]
      .filter((icon) => icon.getClientRects().length > 0)
      .map((icon) => {
        const tag = icon.tagName.toLowerCase();
        const { color, fill, filter } = getComputedStyle(icon);
        return {
          card: card.querySelector(".card-title").textContent.trim(),
          tag,
          wanted: tag === "img" ? `brightness(0) invert(${Number(light)})` : `${tone} none`,
          drawn: tag === "img" ? filter : `${tag === "svg" ? fill : color} ${filter}`,
        };
      });
  });
}

/**
 * Args:
 *   card: a tile under the mouse or with the keyboard focus.
 *   selector: the element of the tile to read.
 *   property: its CSS property that holds the color.
 *
 * Returns:
 *   the lowest contrast of that color against the ends of the tile's ground,
 *   each with and without the light that follows the mouse.
 */
function lowestContrast(card, { selector, property }) {
  const context = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const luminance = (...layers) => {
    layers.forEach((layer) => {
      context.fillStyle = layer;
      context.fillRect(0, 0, 1, 1);
    });
    const [r, g, b] = [...context.getImageData(0, 0, 1, 1).data].map((channel) => {
      const share = channel / 255;
      return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const stops = (image) => image.match(/(?:rgba?|color)\([^()]*\)/g);
  const [light] = stops(getComputedStyle(card, "::before").backgroundImage);
  const ink = luminance(getComputedStyle(card.querySelector(selector)).getPropertyValue(property));
  const grounds = stops(getComputedStyle(card).backgroundImage).flatMap((stop) => [luminance(stop), luminance(stop, light)]);
  return Math.min(...grounds.map((ground) => (Math.max(ground, ink) + 0.05) / (Math.min(ground, ink) + 0.05)));
}

async function assertFocusRing(tile, label) {
  const link = tile.locator(FOCUS_RING.selector);
  await expect(link, `${label}: the focused link must carry a ring`).toHaveCSS("outline-style", "solid");
  await expect(link, `${label}: the ring must be wide enough to see`).toHaveCSS("outline-width", "2px");
  expect(
    await tile.evaluate(lowestContrast, FOCUS_RING),
    `${label}: the focus ring must keep contrast 3`,
  ).toBeGreaterThanOrEqual(3);
}

async function clickIfVisible(locator) {
  if (await locator.isVisible().catch(() => false)) {
    await locator.click({ timeout: resolveTimeout(10_000) });
  }
}

async function hoverIfVisible(locator) {
  if (await locator.isVisible().catch(() => false)) {
    await locator.hover({ timeout: resolveTimeout(10_000) });
  }
}

async function openBurger(page, menu) {
  const toggler = page.locator(`.menu-${menu} .navbar-toggler`).first();
  if (await toggler.isVisible().catch(() => false)) {
    await toggler.click({ timeout: resolveTimeout(10_000) });
    await page
      .locator(`.menu-${menu} .navbar-collapse.show`)
      .waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
  }
}

function openMenu(menu, pick) {
  return async (page) => {
    await openBurger(page, menu);
    const toggles = page.locator(`.menu-${menu} .nav-item.dropdown > .dropdown-toggle`);
    await clickIfVisible(pick === "last" ? toggles.last() : toggles.nth(pick));
  };
}

exports.register = function (shared) {
  async function openPortalWith(page, reducedMotion) {
    await page.emulateMedia({ reducedMotion });
    await gotoOnion(page, `${baseUrl()}/`);
    await shared.waitForDashboardReady(page);
  }

  const openPortal = (page) => openPortalWith(page, "reduce");

  test("design: corporate tokens apply in light and dark mode", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    await assertDesignTokens(page, "dashboard");
  });

  test("design: portal text stays readable in light and dark mode", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    await assertLightAndDark(page, "body", "dashboard");
    await assertReadable(
      page,
      [
        "header.header",
        ...[
          "header.header h1",
          ".navbar .nav-link",
          ".card .card-title",
          ".card .card-text",
          ".card .btn",
          ".footer a",
        ].map((selector) => ({ selector, optional: true })),
      ],
      "dashboard",
    );
  });

  test("design: portal page, header, navigation and scroll thumb take their tokens in light and dark mode", async ({
    page,
  }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    for (const mode of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: mode });
      await assertToken(page, "body", "background-color", "--design-surface-1", `dashboard page ${mode}`);
      await assertToken(page, "header.header", "background-color", "--dashboard-frame-surface", `dashboard header ${mode}`);
      await assertToken(page, ".navbar.menu-header", "background-color", "--dashboard-frame-surface", `dashboard navbar ${mode}`);
      await assertToken(page, ".portui-frame-top", "border-left-color", "--design-primary", `dashboard header frame ${mode}`);
      await assertToken(page, ".portui-frame-bottom", "border-right-color", "--design-primary", `dashboard footer frame ${mode}`);
      await assertToken(page, ".navbar.menu-header", "color", "--design-text", `dashboard navbar text ${mode}`);
      await assertToken(page, "#scroll-thumb", "background-color", "--design-neutral-400", `dashboard scroll thumb ${mode}`);
    }
    await page.emulateMedia({ colorScheme: null });
  });

  test("design: tiles stand on coloured grounds, take the text token and stay readable in light and dark mode", async ({
    page,
  }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    const tiles = page.locator(TILES);
    test.skip((await tiles.count()) === 0, "this deployment renders no card");
    for (const mode of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: mode });
      await assertToken(page, PLAIN_TILE, "color", "--design-text", `dashboard tile text ${mode}`);
      const grounds = await tiles.evaluateAll((cards) => cards.map((card) => getComputedStyle(card).backgroundColor));
      expect(
        new Set(grounds).size,
        `dashboard tiles ${mode}: neighbouring tiles must differ in their ground, got ${grounds.join(" ")}`,
      ).toBeGreaterThanOrEqual(Math.min(3, grounds.length));
    }
    await page.emulateMedia({ colorScheme: null });
    await assertReadable(
      page,
      [
        `${PLAIN_TILE} .card-title`,
        ...[`${PLAIN_TILE} .card-text`, `${BIG_TILE} .card-title`, `${BIG_TILE} .card-text`].map((selector) => ({
          selector,
          optional: true,
        })),
      ],
      "dashboard tiles",
    );
  });

  test("design: every tile icon, Font Awesome and Simple Icons alike, is drawn in the tone of its tile in light and dark mode", async ({
    page,
  }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    const drawn = page.locator(`${PLAIN_TILE} .card-img-top :is(svg, i):visible`);
    if ((await drawn.count()) > 0) {
      await drawn.first().evaluate((icon) => icon.setAttribute("data-design-icon", ""));
      await assertReadable(page, ["[data-design-icon]"], "dashboard tile icons", 3);
    }
    await shared.revealCard(page, "web-app-keycloak");
    const tiles = page.locator(TILES);
    test.skip((await tiles.count()) === 0, "this deployment renders no card");
    for (const size of ["tiles as laid out", "large tiles"]) {
      if (size === "large tiles") {
        await tiles.evaluateAll((cards) => cards.forEach((card) => card.parentElement.classList.add("portui-big")));
      }
      for (const mode of ["light", "dark"]) {
        await page.emulateMedia({ colorScheme: mode });
        const icons = await tiles.evaluateAll(iconsOf);
        const label = `dashboard icons on ${size} ${mode}`;
        expect(icons.length, `${label}: no tile shows an icon`).toBeGreaterThan(0);
        if (isServiceEnabled("simpleicons")) {
          expect(
            icons.some((icon) => icon.tag !== "i"),
            `${label}: no tile shows a Simple Icons logo to compare with the Font Awesome icons`,
          ).toBe(true);
        }
        expect(
          icons.filter((icon) => icon.drawn !== icon.wanted),
          `${label}: an icon in another tone than its tile names breaks the palette`,
        ).toEqual([]);
      }
    }
    await page.emulateMedia({ colorScheme: null });
  });

  test("design: the keyboard focus stays visible on every tone of tile in light and dark mode", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    await page.keyboard.press("Tab");
    const tiles = page.locator(PLAIN_TILE);
    test.skip((await tiles.count()) === 0, "this deployment renders no plain card");
    for (const index of [0, 1, 2].slice(0, await tiles.count())) {
      await tiles.nth(index).locator("a[href]").first().focus();
      for (const mode of ["light", "dark"]) {
        await page.emulateMedia({ colorScheme: mode });
        await assertFocusRing(tiles.nth(index), `dashboard tile ${index} ${mode}`);
      }
    }
    await page.emulateMedia({ colorScheme: null });
  });

  test("design: text and focus ring of the large tile stay visible with a dark, a bright and a middle corporate color", async ({
    page,
  }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    const tile = page.locator(TILES).first();
    test.skip((await tile.count()) === 0, "this deployment renders no card");
    await tile.evaluate((card) => card.parentElement.classList.add("portui-big"));
    await page.keyboard.press("Tab");
    await tile.locator("a[href]").first().focus();
    await tile.hover({ timeout: resolveTimeout(10_000) });
    for (const { primary, active, on } of PRIMARIES) {
      await page.evaluate(
        (tokens) => Object.entries(tokens).forEach(([name, value]) => document.documentElement.style.setProperty(name, value)),
        {
          "--design-primary": primary,
          "--design-primary-active": active,
          "--design-on-primary": `rgb(${on})`,
          "--design-on-primary-rgb": on,
        },
      );
      for (const mode of ["light", "dark"]) {
        await page.emulateMedia({ colorScheme: mode });
        expect(
          await tile.evaluate(lowestContrast, TITLE),
          `dashboard large tile on ${primary} ${mode}: the text must keep contrast 4.5 under the light`,
        ).toBeGreaterThanOrEqual(4.5);
        await assertFocusRing(tile, `dashboard large tile on ${primary} ${mode}`);
      }
    }
    await page.emulateMedia({ colorScheme: null });
  });

  test("motion: a tile glides in and lights up under the mouse, and both stay away for a visitor who asks for less motion", async ({
    page,
  }) => {
    skipUnlessServiceEnabled("design");
    const tile = page.locator(TILES).first();
    const lightAt = async (x) => {
      await tile.hover({ position: { x, y: 30 }, timeout: resolveTimeout(10_000) });
      return tile.evaluate((card) => card.style.getPropertyValue("--dashboard-light-x"));
    };
    const moves = () =>
      tile.evaluate((card) => {
        const running = card.getAnimations({ subtree: true });
        running.filter((animation) => animation instanceof CSSTransition).forEach((transition) => transition.finish());
        return {
          glide: getComputedStyle(card.parentElement).animationName,
          icon: getComputedStyle(card.querySelector(".card-img-top")).scale,
          light: getComputedStyle(card, "::before").opacity,
        };
      });
    await openPortalWith(page, "no-preference");
    test.skip((await tile.count()) === 0, "this deployment renders no card");
    let spot = 40;
    await expect
      .poll(() => lightAt((spot = spot === 40 ? 41 : 40)), {
        timeout: resolveTimeout(10_000),
        message: "dashboard: the tile must learn where the mouse is",
      })
      .toMatch(/px$/);
    const first = await lightAt(40);
    expect(await lightAt(120), "dashboard: the light must move with the mouse").not.toBe(first);
    const glides = await page.evaluate(() => CSS.supports("animation-timeline: view()"));
    expect(await moves(), "dashboard: the tile must glide in, its icon grow and its light shine").toEqual({
      glide: glides ? "dashboard-glide" : "none",
      icon: "1.08",
      light: "1",
    });
    await openPortalWith(page, "reduce");
    expect(await lightAt(40), "dashboard: no moving light with reduced motion").toBe("");
    expect(await moves(), "dashboard: nothing glides, grows or shines with reduced motion").toEqual({
      glide: "none",
      icon: "none",
      light: "0",
    });
    await page.emulateMedia({ reducedMotion: null });
  });

  test("design: the current language is filled with the primary color and its text", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    await openMenu("header", "last")(page);
    const active = ".menu-header .language-menu.show .dropdown-item.active";
    await expect(page.locator(active)).toBeVisible({ timeout: resolveTimeout(10_000) });
    for (const mode of ["light", "dark"]) {
      await page.emulateMedia({ colorScheme: mode });
      await assertToken(page, active, "background-color", "--design-primary", `dashboard current language ${mode}`);
      await assertToken(page, active, "color", "--design-on-primary", `dashboard current language text ${mode}`);
    }
    await page.emulateMedia({ colorScheme: null });
    await assertReadable(page, [active], "dashboard current language");
  });

  test("design: an open menu entry follows the color mode and stays readable with its items", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    await openMenu("header", 0)(page);
    await assertLightAndDark(page, ".menu-header .nav-link.show", "dashboard open menu");
    await assertReadable(
      page,
      [".menu-header .nav-link.show", ".menu-header .dropdown-menu.show .dropdown-item"],
      "dashboard open menu",
    );
  });

  test("design: a submenu box encloses its first entry", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    await openMenu("header", 0)(page);
    const submenu = page.locator(".menu-header .dropdown-menu.show .dropdown-submenu").first();
    test.skip((await submenu.count()) === 0, "the first header menu of this deployment has no submenu");
    await submenu.locator("> .dropdown-toggle").hover({ timeout: resolveTimeout(10_000) });
    const box = submenu.locator("> .dropdown-menu");
    await expect(box).toBeVisible();
    const [boxBottom, entryBottom] = await box.evaluate((menu) => [
      menu.getBoundingClientRect().bottom,
      menu.firstElementChild.getBoundingClientRect().bottom,
    ]);
    expect(boxBottom, "dashboard: the submenu box must reach below its first entry").toBeGreaterThanOrEqual(
      entryBottom,
    );
  });

  test("design: a hovered card is not filtered and keeps its text readable", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await openPortal(page);
    const card = page.locator(".card").first();
    test.skip((await card.count()) === 0, "this deployment renders no card");
    await card.hover({ timeout: resolveTimeout(10_000) });
    expect(
      await card.evaluate((element) => getComputedStyle(element).filter),
      "dashboard: a hovered card must not be filtered",
    ).toBe("none");
    await assertReadable(page, [".card:hover .card-title"], "dashboard hovered card");
  });

  test("design: gallery of portal states", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    test.skip(!galleryEnabled(), "INFINITO_PLAYWRIGHT_KEEP is not true");
    test.setTimeout(resolveTimeout(900_000));
    const base = baseUrl();

    await page.emulateMedia({ reducedMotion: "reduce" });
    await captureDesignGallery(page, [
      { name: "start", url: `${base}/` },
      { name: "start-de", url: `${base}/de` },
      { name: "start-ja", url: `${base}/ja` },
      { name: "start-ar-rtl", url: `${base}/ar` },
      { name: "nav-burger", url: `${base}/`, prepare: (page) => openBurger(page, "header") },
      { name: "header-menu-first", url: `${base}/`, prepare: openMenu("header", 0) },
      { name: "header-menu-second", url: `${base}/`, prepare: openMenu("header", 1) },
      { name: "header-menu-last", url: `${base}/`, prepare: openMenu("header", "last") },
      {
        name: "header-submenu",
        url: `${base}/`,
        prepare: async (page) => {
          await openMenu("header", 0)(page);
          await hoverIfVisible(page.locator(".menu-header .dropdown-submenu > .dropdown-toggle").first());
        },
      },
      {
        name: "language-item-hover",
        url: `${base}/`,
        prepare: async (page) => {
          await openMenu("header", "last")(page);
          await hoverIfVisible(page.locator(".menu-header .dropdown-menu.show .dropdown-item").nth(2));
        },
      },
      { name: "footer-menu-first", url: `${base}/`, prepare: openMenu("footer", 0) },
      { name: "footer-menu-last", url: `${base}/`, prepare: openMenu("footer", "last") },
      {
        name: "cards",
        url: `${base}/`,
        prepare: (page) => page.locator(".card:visible").last().scrollIntoViewIfNeeded({ timeout: resolveTimeout(10_000) }),
      },
      { name: "card-hover", url: `${base}/`, prepare: (page) => hoverIfVisible(page.locator(".card").first()) },
      {
        name: "focus-ring",
        url: `${base}/`,
        prepare: async (page) => {
          await page.keyboard.press("Tab");
          await page.keyboard.press("Tab");
        },
      },
      {
        name: "tooltip",
        url: `${base}/`,
        prepare: async (page) => {
          await openBurger(page, "header");
          await hoverIfVisible(page.locator('.menu-header .nav-link[data-bs-toggle="tooltip"]').first());
          await page.locator(".tooltip.show").waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
        },
      },
      { name: "fullscreen", url: `${base}/?fullscreen=1` },
      { name: "fullwidth", url: `${base}/?fullwidth=1` },
      {
        name: "modal-contact",
        url: `${base}/`,
        prepare: async (page) => {
          await openMenu("footer", "last")(page);
          await clickIfVisible(page.locator(".menu-footer .dropdown-menu.show .dropdown-item").first());
          await page.locator(".modal.show").waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
        },
      },
      {
        name: "footer",
        url: `${base}/`,
        prepare: (page) => page.locator(".footer").scrollIntoViewIfNeeded().catch(() => {}),
      },
    ]);
  });
};
