const { test, expect } = require("@playwright/test");

const {
  assertDesignTokens,
  assertLightAndDark,
  assertReadable,
  assertToken,
  captureDesignGallery,
  galleryEnabled,
  tokenValue,
} = require("./design");
const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, requireDotenvValue } = require("./personas");
const { assertSky, pinLegible } = require("./cosmos-sky");
const { isServiceEnabled, skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { pollStatus } = require("./_shared");

const base = normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL"));
const logoUrl = decodeDotenvQuotedValue(process.env.DESIGN_LOGO_URL || "");
const designTitle = decodeDotenvQuotedValue(process.env.DESIGN_TITLE || "");

const MODES = ["light", "dark"];
const MAIN = "main";
const HEADER = "header.sticky";
const SIDEBAR = "#left-sidebar";
const SIDEBAR_LINK = `${SIDEBAR} a.reference`;
const SWITCH = "button[title='Toggle color scheme']";
const MENU = "header button.md\\:hidden";
const SEARCH = "#search-input";
const BREADCRUMBS = "nav[aria-label='breadcrumbs']";
const CONTENT_LINK = "#content a.reference.external";
const CONTENTS_LINK = "#content .toctree-wrapper a";
const CODE = `${MAIN} div.highlight pre`;
const INLINE_CODE = `${MAIN} code:not(pre code)`;
const COPY = `${MAIN} div.highlight button.copy`;
const ICON = "header a img[alt='Logo']:not(.hidden)";
const SIDEBAR_LOGO = ".sidebar-logo img";
const SITE = "/deployed";
const HOME = `${SITE}/`;
const README = `${SITE}/README.html`;
const ROLE_README = `${SITE}/roles/web-app-listmonk/README.html`;
const CURRENT_PAGE = `${SITE}/CODE_OF_CONDUCT.html#our-pledge`;
const GUIDE = `${SITE}/docs/contributing/environment/setup.html`;
const NOT_FOUND = "/design-gallery-missing.html";
const STORE_KEY = "_x_darkMode";
const READY = 10_000;
const BUILD = 5_300_000;
const BUILD_TIMEOUT = 5_400_000;

test.use({ ignoreHTTPSErrors: true });

let deployedSite = null;

/**
 * Args:
 *   page: Playwright page whose request context polls the deployed site.
 *
 * Returns:
 *   The shared poll, resolved once the deployed version serves its Sphinx
 *   site instead of its build placeholder.
 */
function deployedSiteBuilt(page) {
  deployedSite ??= pollStatus(
    page.request,
    `${base}${HOME}`,
    200,
    "Expected the Sphinx site of the deployed working tree to be built",
    BUILD,
  );
  return deployedSite;
}

/**
 * Args:
 *   page: Playwright page whose next documents drop the stored theme choice, so each one follows the emulated color scheme.
 */
async function followScheme(page) {
  await page.addInitScript((key) => {
    if (location.protocol.startsWith("http")) localStorage.removeItem(key);
  }, STORE_KEY);
}

/**
 * Args:
 *   page: Playwright page whose finite animations must have ended.
 */
async function animationsSettled(page) {
  await expect
    .poll(
      () =>
        page.evaluate(() =>
          document
            .getAnimations()
            .some((a) => a.playState === "running" && a.effect?.getComputedTiming().iterations !== Infinity),
        ),
      { message: "every finite animation of the page must have ended", timeout: resolveTimeout(READY) },
    )
    .toBe(false);
}

/**
 * Args:
 *   page: Playwright page that must show the selector without a running animation.
 *   selector: ready selector of the state to capture.
 */
async function shown(page, selector) {
  await expect(page.locator(selector).first()).toBeVisible({ timeout: resolveTimeout(READY) });
  await animationsSettled(page);
}

/**
 * Args:
 *   page: Playwright page whose dark class and design theme must equal the emulated color scheme.
 */
async function expectSchemeFollowed(page) {
  const prefersDark = await page.evaluate(() => matchMedia("(prefers-color-scheme: dark)").matches);
  const mode = prefersDark ? "dark" : "light";
  await expect(page.locator("html"), "html.dark must follow the emulated color scheme").toHaveClass(
    prefersDark ? /(^|\s)dark(\s|$)/ : /^(?!.*(^|\s)dark(\s|$))/,
  );
  await expect(page.locator("html")).toHaveAttribute("data-design-theme", mode);
}

/**
 * Args:
 *   page: Playwright page that opens the site path and waits for its content.
 *   path: site path to open, including the version segment.
 */
async function open(page, path) {
  await deployedSiteBuilt(page);
  await gotoOnion(page, `${base}${path}`);
  expect(
    new URL(page.url()).pathname,
    `Expected ${path} itself; a path the version has no file for answers with a redirect to its index`,
  ).toBe(path.split("#")[0]);
  await shown(page, MAIN);
}

/**
 * Args:
 *   page: Playwright page whose sidebar is opened as a drawer when the viewport hides it.
 */
async function openSidebar(page) {
  const menu = page.locator(MENU).first();
  if (await menu.isVisible()) {
    await menu.click({ timeout: resolveTimeout(READY) });
    await shown(page, `${SIDEBAR}.translate-x-0`);
  }
}

/**
 * Args:
 *   page: Playwright page whose body background is returned.
 */
function bodyBackground(page) {
  return page.evaluate(() => getComputedStyle(document.body).backgroundColor);
}

function views() {
  const view = (name, path, selector = MAIN) => ({
    name,
    url: `${base}${path}`,
    prepare: async (page) => {
      await shown(page, selector);
      await expectSchemeFollowed(page);
    },
  });
  const state = (name, path, act) => ({
    name,
    url: `${base}${path}`,
    prepare: async (page) => {
      await shown(page, MAIN);
      await expectSchemeFollowed(page);
      await act(page);
      await animationsSettled(page);
    },
  });
  return [
    view("home", HOME),
    state("home-switch", HOME, async (page) => {
      const dark = await page.evaluate(() => document.documentElement.classList.contains("dark"));
      await page.locator(SWITCH).click({ timeout: resolveTimeout(READY) });
      await expect(page.locator("html")).toHaveAttribute("data-design-theme", dark ? "light" : "dark");
    }),
    view("readme", README),
    view("changelog", `${SITE}/CHANGELOG.html`),
    view("guide", GUIDE, CODE),
    view("architecture", `${SITE}/docs/architecture/central-engines.html`),
    view("roles-index", `${SITE}/roles/index.html`),
    view("glossary", `${SITE}/roles/ansible_role_glosar.html`),
    view("role-readme", ROLE_README, BREADCRUMBS),
    view("role-vars", `${SITE}/roles/web-app-listmonk/vars/main.html`),
    view("group-vars", `${SITE}/group_vars/all/02_tls.html`),
    view("yaml-index", `${SITE}/generated/yaml_index.html`),
    view("api-package", `${SITE}/generated/modules/cli.html`),
    view("api-module", `${SITE}/generated/modules/cli.core.html`),
    view("module-index", `${SITE}/py-modindex.html`),
    view("genindex", `${SITE}/genindex.html`),
    view("search", `${SITE}/search.html`, SEARCH),
    view("search-results", `${SITE}/search.html?q=listmonk`, "#search-results li"),
    state("search-focus", HOME, (page) => page.locator(SEARCH).focus()),
    state("code-copy-hover", GUIDE, async (page) => {
      await page.locator(`${MAIN} div.highlight`).first().hover();
      await page.locator(COPY).first().hover();
    }),
    state("sidebar-current", CURRENT_PAGE.split("#")[0], async (page) => {
      await page.evaluate((hash) => {
        location.hash = hash;
      }, `#${CURRENT_PAGE.split("#")[1]}`);
      await openSidebar(page);
      await shown(page, `${SIDEBAR} a.current`);
    }),
    state("sidebar-expanded", HOME, async (page) => {
      await openSidebar(page);
      const item = page.locator(`${SIDEBAR} .full-index li[x-data*='expanded: false']`).first();
      await item.locator(".toggle-button").first().dispatchEvent("click");
      await expect(item.locator("ul").first()).toBeVisible({ timeout: resolveTimeout(READY) });
    }),
    state("nav-focus", HOME, async (page) => {
      await openSidebar(page);
      await page.locator(SIDEBAR_LINK).first().focus();
      await page.keyboard.press("Tab");
    }),
    state("mobile-drawer", HOME, openSidebar),
    state("header-scrolled", GUIDE, (page) => page.evaluate(() => window.scrollTo(0, 600))),
    { name: "not-found", url: `${base}${NOT_FOUND}`, prepare: (page) => shown(page, "body") },
  ];
}

test("design: corporate tokens apply in light and dark mode", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  test.setTimeout(resolveTimeout(BUILD_TIMEOUT));
  await open(page, HOME);
  await assertDesignTokens(page, "sphinx");
});

test("design: a page without the theme switch follows the browser scheme", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  await gotoOnion(page, `${base}${NOT_FOUND}`);
  await expect(page.locator("body")).toBeVisible({ timeout: resolveTimeout(READY) });
  await expect(page.locator("html")).not.toHaveAttribute("data-design-theme", /.+/);
  if (isServiceEnabled("cosmos")) {
    for (const mode of MODES) {
      await page.emulateMedia({ colorScheme: mode });
      await assertSky(page, ["html", "body"], [], `server error page ${mode}`);
    }
    await page.emulateMedia({ colorScheme: null });
    return;
  }
  await assertLightAndDark(page, "body", "server error page");
});

test("design: pages take surface, text, link and dividers from the palette", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  test.setTimeout(resolveTimeout(BUILD_TIMEOUT));
  await followScheme(page);
  const sky = isServiceEnabled("cosmos");
  for (const mode of MODES) {
    await page.emulateMedia({ colorScheme: mode });
    await open(page, README);
    await expectSchemeFollowed(page);
    if (sky) {
      await assertSky(page, ["html", "body", SIDEBAR], [MAIN, SIDEBAR], `page ${mode}`);
    } else {
      await assertToken(page, "body", "background-color", "--design-surface-1", `page ${mode}`);
      await assertToken(page, "body", "color", "--design-text", `text ${mode}`);
    }
    await assertToken(page, HEADER, "border-bottom-color", "--design-border", `header divider ${mode}`);
    await open(page, GUIDE);
    await expectSchemeFollowed(page);
    await assertToken(page, INLINE_CODE, "background-color", "--design-surface-3", `inline code ${mode}`);
    await assertToken(page, INLINE_CODE, "color", "--design-text", `inline code text ${mode}`);
    await assertToken(page, `${MAIN} pre`, "border-top-color", "--design-border", `code block divider ${mode}`);
    if (sky) {
      await pinLegible(page, "all");
      await assertToken(page, CONTENT_LINK, "color", "--cosmos-text", `content link on the sky ${mode}`);
      await pinLegible(page, "top");
      await assertToken(page, CONTENT_LINK, "color", "--design-link", `content link on the surface ${mode}`);
      await pinLegible(page, "all");
      await assertToken(page, CODE, "background-color", "--design-surface-1", `code block surface on the sky ${mode}`);
    } else {
      await assertToken(page, CONTENT_LINK, "color", "--design-link", `content link ${mode}`);
    }
  }
  await page.emulateMedia({ colorScheme: null });
  await assertLightAndDark(page, sky ? INLINE_CODE : MAIN, "sphinx page");
  await assertReadable(
    page,
    sky ? [CODE] : [`${MAIN} h1`, `${MAIN} p`, CONTENT_LINK, CODE, { selector: SIDEBAR_LINK, optional: true }, "footer p"],
    "sphinx page",
  );
});

test("design: the table of contents takes the readable text colour over the sky", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  skipUnlessServiceEnabled("cosmos");
  test.setTimeout(resolveTimeout(BUILD_TIMEOUT));
  await followScheme(page);
  for (const mode of MODES) {
    await page.emulateMedia({ colorScheme: mode });
    await open(page, HOME);
    await assertSky(page, ["html", "body"], [MAIN], `table of contents ${mode}`);
    await assertToken(page, CONTENTS_LINK, "color", "--cosmos-text", `table of contents ${mode}`);
  }
});

test("design: the native switch drives the palette and the design theme attribute", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  test.setTimeout(resolveTimeout(BUILD_TIMEOUT));
  await followScheme(page);
  await page.emulateMedia({ colorScheme: "light" });
  await open(page, HOME);
  await expectSchemeFollowed(page);
  const sky = isServiceEnabled("cosmos");
  const surface = () => (sky ? tokenValue(page, "--design-surface-1", "background-color") : bodyBackground(page));
  const light = await surface();
  await expect(page.locator(SWITCH)).toBeVisible({ timeout: resolveTimeout(READY) });
  await page.locator(SWITCH).click();
  await expect(page.locator("html")).toHaveAttribute("data-design-theme", "dark");
  if (sky) {
    await assertSky(page, ["html", "body"], [MAIN], "page after the switch");
  } else {
    await assertToken(page, "body", "background-color", "--design-surface-1", "page after the switch");
  }
  expect(await surface(), "the switch must change the page surface").not.toBe(light);
  await page.locator(SWITCH).click();
  await expect(page.locator("html")).toHaveAttribute("data-design-theme", "light");
  expect(await surface()).toBe(light);
});

test("design: a stored dark choice wins over a light browser and reaches the design theme on load", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  test.setTimeout(resolveTimeout(BUILD_TIMEOUT));
  await page.emulateMedia({ colorScheme: "light" });
  await open(page, HOME);
  await page.locator(SWITCH).click();
  await expect(page.locator("html")).toHaveAttribute("data-design-theme", "dark");
  await open(page, ROLE_README);
  await expect(page.locator("html")).toHaveClass(/(^|\s)dark(\s|$)/);
  await expect(page.locator("html")).toHaveAttribute("data-design-theme", "dark");
  if (isServiceEnabled("cosmos")) {
    await assertSky(page, ["html", "body"], [MAIN], "stored dark choice");
  } else {
    await assertToken(page, "body", "background-color", "--design-surface-1", "stored dark choice");
  }
});

test("design: the selected sidebar entry and the search field keep readable palette states", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  test.setTimeout(resolveTimeout(BUILD_TIMEOUT));
  await followScheme(page);
  for (const mode of MODES) {
    await page.emulateMedia({ colorScheme: mode });
    await open(page, CURRENT_PAGE);
    await expectSchemeFollowed(page);
    await shown(page, `${SIDEBAR} a.current`);
    await assertToken(page, `${SIDEBAR} a.current`, "background-color", "--design-surface-active", `current entry ${mode}`);
    await assertToken(page, `${SIDEBAR} a.current`, "color", "--design-text", `current entry text ${mode}`);
    await assertToken(page, SEARCH, "border-top-color", "--design-border-strong", `search field ${mode}`);
    await page.locator(SEARCH).focus();
    await assertToken(page, SEARCH, "background-color", "--design-surface-hover", `focused search field ${mode}`);
    await page.locator(SIDEBAR_LINK).first().focus();
    await page.keyboard.press("Tab");
    await assertToken(page, `${SIDEBAR} :focus-visible`, "outline-color", "--design-link", `focused sidebar entry ${mode}`);
  }
  await page.emulateMedia({ colorScheme: null });
  await assertReadable(page, [`${SIDEBAR} a.current`, SEARCH], "sidebar and search states");
});

test("design: the role stylesheet keeps the breadcrumb navigation visible", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  test.setTimeout(resolveTimeout(BUILD_TIMEOUT));
  await open(page, ROLE_README);
  await expect(page.locator(BREADCRUMBS)).toBeVisible({ timeout: resolveTimeout(READY) });
  await expect(page.locator(SWITCH)).toBeVisible({ timeout: resolveTimeout(READY) });
});

test("design: logo, icon and favicon come from the design lookup", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  test.skip(!logoUrl, "logo replacement is disabled for this role");
  test.setTimeout(resolveTimeout(BUILD_TIMEOUT));
  const iconUrl = requireDotenvValue(process.env.DESIGN_ICON_URL, "DESIGN_ICON_URL");
  const faviconUrl = requireDotenvValue(process.env.DESIGN_FAVICON_URL, "DESIGN_FAVICON_URL");
  await page.setViewportSize({ width: 1440, height: 900 });
  await open(page, HOME);
  await expect(page.locator(SIDEBAR_LOGO)).toHaveCSS("content", `url("${logoUrl}")`);
  const logo = await page.locator(SIDEBAR_LOGO).boundingBox();
  expect(logo.width, "the sidebar logo is a wide lockup").toBeGreaterThan(logo.height * 2);
  await expect(page.locator(ICON)).toHaveCSS("content", `url("${iconUrl}")`);
  const icon = await page.locator(ICON).boundingBox();
  expect(Math.abs(icon.width - icon.height), "the header icon stays square").toBeLessThan(2);
  await expect(page.locator("link[rel~='icon']")).toHaveAttribute("href", faviconUrl);
  for (const url of [logoUrl, iconUrl, faviconUrl]) {
    expect(
      await page.evaluate(
        (src) =>
          new Promise((resolve) => {
            const image = new Image();
            image.onload = () => resolve(image.naturalWidth > 0);
            image.onerror = () => resolve(false);
            image.src = src;
          }),
        url,
      ),
      `the page must be allowed to load ${url}`,
    ).toBe(true);
  }
});

test("design: the documentation renders the configured title in the tab, header, breadcrumbs and drawer", async ({
  page,
}) => {
  skipUnlessServiceEnabled("design");
  test.skip(!designTitle, "title replacement is disabled for this role");
  const escaped = designTitle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  await page.setViewportSize({ width: 1440, height: 900 });
  await open(page, ROLE_README);
  await expect(page).toHaveTitle(new RegExp(`\\| ${escaped}$`));
  await expect(page.locator("header a > span.font-bold")).toHaveText(designTitle);
  await expect(page.locator(`${BREADCRUMBS} > a:first-child > span`)).toHaveText(designTitle);
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, HOME);
  await openSidebar(page);
  await expect(page.locator(`${SIDEBAR} > a > span.font-bold`)).toHaveText(designTitle);
});

test("design: gallery of index, guides, role pages, generated pages, search, sidebar and switch states", async ({
  page,
}) => {
  skipUnlessServiceEnabled("design");
  test.skip(!galleryEnabled(), "INFINITO_PLAYWRIGHT_KEEP is not true");
  test.setTimeout(resolveTimeout(1_800_000));
  await followScheme(page);
  await deployedSiteBuilt(page);
  await captureDesignGallery(page, views());
});
