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
const { COSMOS_SKY, TRANSPARENT, pinLegible } = require("./cosmos-sky");
const { apiGetOnion, decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl } = require("./personas");
const { skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");
const { isOnionTarget, resolveTimeout } = require("./timeouts");

const MODES = ["light", "dark"];
const DESKTOP = { width: 1440, height: 900 };
const MOBILE = { width: 390, height: 844 };
const GUTTER = 16;
const AAA = 7;
const FORBIDDEN = 403;
const NOT_FOUND = 404;
const MISSING_PAGE = "/design-missing-page";
const ICON = "link[rel~='icon']";
const HEADING = "h1";
const TEXT = [HEADING, "h2", "p", "strong"];
const WEATHER_CREDIT = "[data-weather-credit]";
const PAGE_TEXT = `:is(h1, h2, p, a):not(#infinito-consent *, #infinito-ai-notice *, ${WEATHER_CREDIT} *)`;
const MAIL_LINK = "a[href^='mailto:']";
const WEB_LINK = `a[href^='http']:not(${WEATHER_CREDIT} *)`;
const SERVER_LINE = "center:last-of-type";
const INJECTION_MARK = "infinito-inj";
const SHEETS = ["/_shared/css/layer.css", "/_shared/css/default.css", "/roles/web-svc-html/"];
const COSMOS_MODULE = /^\/_infinito\/cdn\/roles\/[a-z0-9-]+\/latest\/js\/cosmos\.js$/;
const COSMOS_CACHE_BUSTER = /^[0-9]+$/;
const COSMOS_TAG = "script[type='module'][data-cosmos]";
const SKY_TAG = "script[data-sky]";
const SKYLINE = "cosmos-sky[skyline='on']";
const WEATHER_LAYER = "weather-layer";
const LANDSCAPE = /^\/elevation\/\d+\/\d+\/\d+\.png$/;
const WEATHER = /^\/current\/-?\d+\.\d\/-?\d+\.\d\.json$/;
const CONTENT_BLOCK = "body > :not(cosmos-sky, weather-layer, script, style, template)";

function base() {
  return normalizeBaseUrl(process.env.APP_BASE_URL || "");
}

function imprintUrl() {
  return decodeDotenvQuotedValue(process.env.IMPRINT_URL || "");
}

function imprintTitle() {
  return decodeDotenvQuotedValue(process.env.IMPRINT_TITLE || "");
}

function skipWithoutImprint() {
  test.skip(!imprintUrl(), "IMPRINT_URL is empty: web-svc-legal is not deployed");
}

function designTitle() {
  return decodeDotenvQuotedValue(process.env.DESIGN_TITLE || "");
}

function designFaviconUrl() {
  return decodeDotenvQuotedValue(process.env.DESIGN_FAVICON_URL || "");
}

function skipWithoutBranding() {
  test.skip(!designTitle() || !designFaviconUrl(), "logo or title replacement is switched off");
}

async function assertBranding(page, label) {
  const suffix = ` | ${designTitle()}`;
  await expect
    .poll(() => page.title(), { message: `${label}: the tab title ends with the title of the vhost` })
    .toMatch(new RegExp(`${suffix.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`));
  await expect
    .poll(
      () => page.evaluate((selector) => new URL(document.querySelector(selector)?.href || "about:blank").pathname, ICON),
      { message: `${label}: the tab icon is the corporate favicon` },
    )
    .toBe(new URL(designFaviconUrl()).pathname);
  await expect
    .poll(() => page.evaluate(() => document.querySelectorAll("body img, body svg").length), {
      message: `${label}: the documents of the vhost render no logo of their own`,
    })
    .toBe(0);
}

async function open(page, url) {
  const response = await gotoOnion(page, url);
  await page.waitForLoadState("load", { timeout: resolveTimeout(30_000) });
  await page.locator("body").waitFor({ state: "visible", timeout: resolveTimeout(20_000) });
  return response;
}

async function openUntilAnswered(page, path) {
  const answer = page.waitForResponse((response) => path.test(new URL(response.url()).pathname), { timeout: resolveTimeout(60_000) });
  await open(page, `${base()}/`);
  return answer;
}

async function assertInjected(page, request, label) {
  const found = await page.evaluate((mark) => {
    const walker = document.createTreeWalker(document, NodeFilter.SHOW_COMMENT);
    let marks = 0;
    while (walker.nextNode()) {
      if (walker.currentNode.data === mark) marks += 1;
    }
    return {
      marks,
      first: document.head.firstElementChild.getAttribute("href") || "",
      sheets: Array.from(document.querySelectorAll("link[rel='stylesheet']"), (link) => link.href),
    };
  }, INJECTION_MARK);
  expect(found.marks, `${label}: the document must carry the injection markers`).toBeGreaterThan(0);
  expect(found.first, `${label}: the layer declaration must be the first element of <head>`).toContain(SHEETS[0]);
  for (const path of SHEETS) {
    const href = found.sheets.find((sheet) => sheet.includes(path));
    expect(href, `${label}: a stylesheet under ${path} must be linked`).toBeTruthy();
    const response = await apiGetOnion(request, href, { timeout: resolveTimeout(30_000) });
    expect(response.status(), `${label}: ${href} must be served`).toBe(200);
    expect(response.headers()["content-type"] || "", `${label}: ${href} must be a stylesheet`).toContain("text/css");
  }
}

async function assertPage(page, label) {
  await assertToken(page, "body", "background-color", "--design-surface-1", label);
  await assertToken(page, "body", "color", "--design-text", label);
  await assertToken(page, "body", "font-family", "--design-font", label);
}

async function textColumn(page) {
  return page.evaluate((selector) => {
    const root = document.documentElement;
    const boxes = Array.from(document.querySelectorAll(selector), (node) => node.getBoundingClientRect());
    return {
      client: root.clientWidth,
      left: Math.min(...boxes.map((box) => box.left)),
      right: Math.max(...boxes.map((box) => box.right)),
      scroll: root.scrollWidth,
    };
  }, PAGE_TEXT);
}

function views() {
  const errors = [
    { name: "error-403", url: `${base()}/` },
    { name: "error-404", url: `${base()}${MISSING_PAGE}` },
  ];
  if (!imprintUrl()) return errors;
  const imprint = (name, prepare) => ({
    name,
    url: imprintUrl(),
    prepare: async (page) => {
      await page.locator(HEADING).first().waitFor({ state: "visible", timeout: resolveTimeout(20_000) });
      if (prepare) await prepare(page);
    },
  });
  return [
    imprint("imprint"),
    imprint("imprint-end", (page) => page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))),
    imprint("imprint-link-focus", (page) => page.keyboard.press("Tab")),
    imprint("imprint-link-hover", (page) => page.locator(WEB_LINK).hover({ timeout: resolveTimeout(10_000) })),
    ...errors,
  ];
}

exports.register = function () {
  test.describe("design", () => {
    test("design: corporate tokens apply in light and dark mode", async ({ page }) => {
      skipUnlessServiceEnabled("design");
      await open(page, `${base()}/`);
      await assertDesignTokens(page, "html");
    });

    test("design: the injection reaches the page the proxy answers the root with", async ({ page, request }) => {
      skipUnlessServiceEnabled("design");
      await open(page, `${base()}/`);
      await assertInjected(page, request, "html root");
    });

    test("design: the 403 page of the proxy takes surface, text, font and divider from the tokens", async ({ page }) => {
      skipUnlessServiceEnabled("design");
      skipUnlessServiceDisabled("cosmos");
      const response = await open(page, `${base()}/`);
      test.skip(response.status() !== FORBIDDEN, "an index document replaces the 403 page of the proxy");
      for (const mode of MODES) {
        const label = `html 403 ${mode}`;
        await page.emulateMedia({ colorScheme: mode });
        await assertPage(page, label);
        await assertToken(page, HEADING, "color", "--design-text", label);
        await assertToken(page, "hr", "border-top-color", "--design-border", label);
      }
      await page.emulateMedia({ colorScheme: null });
      await assertLightAndDark(page, "body", "html 403");
      await assertReadable(page, [HEADING, SERVER_LINE], "html 403", AAA);
    });

    test("design: on a cosmos host the module loads same-origin and the page surface clears for the sky", async ({ page, request }) => {
      skipUnlessServiceEnabled("design");
      skipUnlessServiceEnabled("cosmos");
      await open(page, `${base()}/`);
      const src = await page.locator(COSMOS_TAG).getAttribute("src", { timeout: resolveTimeout(10_000) });
      const url = new URL(src, page.url());
      expect(url.origin, "html cosmos: the module loads from the origin of the page").toBe(new URL(page.url()).origin);
      expect(url.pathname, "html cosmos: the module loads from the same-origin CDN path").toMatch(COSMOS_MODULE);
      expect(url.searchParams.get("v") || "", "html cosmos: the module URL carries the mtime cache buster").toMatch(COSMOS_CACHE_BUSTER);
      const module = await apiGetOnion(request, url.href, { timeout: resolveTimeout(30_000) });
      expect(module.status(), "html cosmos: the module must be served").toBe(200);
      expect(module.headers()["content-type"] || "", "html cosmos: the module must be served as JavaScript").toContain("javascript");
      await page.locator(COSMOS_SKY).waitFor({ state: "attached", timeout: resolveTimeout(20_000) });
      for (const mode of MODES) {
        const label = `html cosmos ${mode}`;
        await page.emulateMedia({ colorScheme: mode });
        await pinLegible(page, "all");
        await expect
          .poll(() => page.locator("body").evaluate((body) => getComputedStyle(body).backgroundColor), {
            message: `${label}: the page surface must let the sky through`,
          })
          .toBe(TRANSPARENT);
        await assertToken(page, "body", "color", "--cosmos-text", label);
        await pinLegible(page, "top");
        expect(
          await page.locator("body").evaluate((body) => getComputedStyle(body).backgroundColor),
          `${label} legible top: the body stays clear so the sky keeps drawing`,
        ).toBe(TRANSPARENT);
        await assertToken(page, CONTENT_BLOCK, "background-color", "--design-surface-1", `${label} legible top`);
        await assertToken(page, CONTENT_BLOCK, "color", "--design-text", `${label} legible top`);
      }
      await page.emulateMedia({ colorScheme: null });
    });

    test.describe("with a visitor whose browser names a place", () => {
      test.use({ timezoneId: "Europe/Berlin" });

      test("design: the landscape of the place stands behind a page with the sky", async ({ page }) => {
        skipUnlessServiceEnabled("design");
        skipUnlessServiceEnabled("cosmos");
        skipUnlessServiceEnabled("horizon");
        test.skip(isOnionTarget(), "the landscape answers only pages served over HTTPS below the primary domain");
        const landscape = await openUntilAnswered(page, LANDSCAPE);
        const { tiles } = JSON.parse(await page.locator(COSMOS_TAG).getAttribute("data-cosmos"));
        expect(new URL(landscape.url()).origin, "html sky: the ground comes from the landscape service of this node").toBe(tiles);
        expect(landscape.status(), "html sky: the landscape service answers this page").toBe(200);
        await expect(page.locator(SKYLINE), "html sky: the sky is told to draw the skyline of the place").toBeAttached();
      });

      test("design: the weather stands behind a page with the sky, without a menu, its credit beside the open panel", async ({ page }) => {
        skipUnlessServiceEnabled("design");
        skipUnlessServiceEnabled("cosmos");
        skipUnlessServiceEnabled("weather");
        test.skip(isOnionTarget(), "the weather answers only pages served over HTTPS below the primary domain");
        const weather = await openUntilAnswered(page, WEATHER);
        const { weather: wired } = JSON.parse(await page.locator(SKY_TAG).getAttribute("data-sky"));
        expect(new URL(weather.url()).origin, "html sky: the weather comes from the weather service of this node").toBe(wired.config.source);
        expect(weather.status(), "html sky: the weather service answers this page").toBe(200);
        await expect(page.locator(WEATHER_LAYER), "html sky: one weather layer stands behind the page").toHaveCount(1);
        await expect(page.locator(WEATHER_LAYER).locator("button, [popover]"), "html sky: the weather brings no menu").toHaveCount(0);
        const credit = page.locator(WEATHER_CREDIT);
        await expect(credit, "html sky: the credit stays away from the page").toBeHidden();
        await page.evaluate(() => window.cosmos.open());
        await expect(credit, "html sky: the credit stands beside the open panel").toBeVisible();
        await page.evaluate(() => window.cosmos.close());
        await expect(credit, "html sky: the credit goes with the panel").toBeHidden();
        await page.evaluate(() => window.cosmos.explore());
        await page.evaluate(() => window.cosmos.open());
        await expect(credit, "html sky: the credit stands beside the panel of an explored sky too").toBeVisible();
      });
    });

    test("design: without cosmos no module loads and the page keeps its surface", async ({ page }) => {
      skipUnlessServiceEnabled("design");
      skipUnlessServiceDisabled("cosmos");
      await open(page, `${base()}/`);
      await expect(page.locator(`${SKY_TAG}, ${WEATHER_LAYER}, ${WEATHER_CREDIT}`), "html: neither landscape nor weather without the sky").toHaveCount(0);
      await expect(page.locator("script[data-cosmos]"), "html: no cosmos module without the cosmos role").toHaveCount(0);
      await expect(page.locator("html[data-cosmos-mode]"), "html: no cosmos mode without the cosmos role").toHaveCount(0);
      for (const mode of MODES) {
        await page.emulateMedia({ colorScheme: mode });
        await assertToken(page, "body", "background-color", "--design-surface-1", `html without cosmos ${mode}`);
      }
      await page.emulateMedia({ colorScheme: null });
    });

    test("design: the root and the 404 page carry the title of the vhost and the corporate favicon", async ({ page }) => {
      skipUnlessServiceEnabled("design");
      skipWithoutBranding();
      const root = await open(page, `${base()}/`);
      await assertBranding(page, "html root");
      if (root.status() === FORBIDDEN) {
        await expect.poll(() => page.title()).toBe(`403 Forbidden | ${designTitle()}`);
      }
      const missing = await open(page, `${base()}${MISSING_PAGE}`);
      expect(missing.status(), `html: ${MISSING_PAGE} must answer the 404 page`).toBe(NOT_FOUND);
      await assertBranding(page, "html 404");
      await expect.poll(() => page.title()).toBe(`404 Not Found | ${designTitle()}`);
      const icon = await apiGetOnion(page.request, designFaviconUrl(), { timeout: resolveTimeout(30_000) });
      expect(`${icon.status()} ${icon.headers()["content-type"] || ""}`, "html: the corporate favicon is served as an image").toMatch(
        /^200 image\//,
      );
    });

    test("design: the injection reaches the imprint", async ({ page, request }) => {
      skipUnlessServiceEnabled("design");
      skipWithoutImprint();
      await open(page, imprintUrl());
      await assertInjected(page, request, "html imprint");
    });

    test("design: the imprint takes surface, text, headings and links from the tokens in both modes", async ({ page }) => {
      skipUnlessServiceEnabled("design");
      skipUnlessServiceDisabled("cosmos");
      skipWithoutImprint();
      await open(page, imprintUrl());
      for (const mode of MODES) {
        const label = `html imprint ${mode}`;
        await page.emulateMedia({ colorScheme: mode });
        await assertPage(page, label);
        for (const selector of TEXT) {
          await assertToken(page, selector, "color", "--design-text", label);
        }
        await assertToken(page, MAIL_LINK, "color", "--design-link", label);
        await assertToken(page, WEB_LINK, "color", "--design-link", label);
      }
      await page.emulateMedia({ colorScheme: null });
    });

    test("design: the imprint stays readable in light and dark mode, also on a hovered and a focused link", async ({ page }) => {
      skipUnlessServiceEnabled("design");
      skipUnlessServiceDisabled("cosmos");
      skipWithoutImprint();
      await open(page, imprintUrl());
      await assertLightAndDark(page, "body", "html imprint");
      await assertReadable(page, TEXT, "html imprint text", AAA);
      await assertReadable(page, [MAIL_LINK, WEB_LINK], "html imprint links");
      await page.locator(WEB_LINK).hover({ timeout: resolveTimeout(10_000) });
      for (const mode of MODES) {
        await page.emulateMedia({ colorScheme: mode });
        const resting = await tokenValue(page, "--design-link", "color");
        await expect
          .poll(() => page.locator(WEB_LINK).evaluate((link) => getComputedStyle(link).color), {
            message: `html imprint ${mode}: a hovered link must leave its resting color`,
          })
          .not.toBe(resting);
      }
      await assertReadable(page, [WEB_LINK], "html imprint hovered link");
      await page.keyboard.press("Tab");
      await expect(page.locator(MAIL_LINK)).toBeFocused();
      for (const mode of MODES) {
        const label = `html imprint ${mode}`;
        await page.emulateMedia({ colorScheme: mode });
        await assertToken(page, MAIL_LINK, "outline-color", "--design-link", label);
        await expect
          .poll(() => page.locator(MAIL_LINK).evaluate((link) => getComputedStyle(link).outlineStyle), {
            message: `${label}: a focused link must draw its outline`,
          })
          .toBe("solid");
      }
      await page.emulateMedia({ colorScheme: null });
    });

    test("design: the imprint keeps a gutter at 390 px and a centered text column at 1440 px", async ({ page }) => {
      skipUnlessServiceEnabled("design");
      skipWithoutImprint();
      await page.setViewportSize(MOBILE);
      await open(page, imprintUrl());
      const narrow = await textColumn(page);
      expect(narrow.scroll, "html imprint 390: the page must not scroll sideways").toBeLessThanOrEqual(narrow.client);
      expect(narrow.left, "html imprint 390: the text must keep its left gutter").toBeGreaterThanOrEqual(GUTTER);
      expect(narrow.client - narrow.right, "html imprint 390: the text must keep its right gutter").toBeGreaterThanOrEqual(
        GUTTER,
      );
      await page.setViewportSize(DESKTOP);
      const wide = await textColumn(page);
      expect(wide.scroll, "html imprint 1440: the page must not scroll sideways").toBeLessThanOrEqual(wide.client);
      expect(wide.right - wide.left, "html imprint 1440: the text column must stay narrower than half the page").toBeLessThan(
        wide.client / 2,
      );
      expect(
        Math.abs(wide.left - (wide.client - wide.right)),
        "html imprint 1440: the text column must sit in the middle of the page",
      ).toBeLessThanOrEqual(1);
    });

    test("design: the imprint keeps its heading and carries the title of the vhost and the corporate favicon", async ({ page }) => {
      skipUnlessServiceEnabled("design");
      skipWithoutImprint();
      skipWithoutBranding();
      await open(page, imprintUrl());
      expect(imprintTitle(), "IMPRINT_TITLE must be set").toBeTruthy();
      await expect(page.locator(HEADING)).toHaveText(imprintTitle());
      await assertBranding(page, "html imprint");
      await expect.poll(() => page.title()).toBe(`${imprintTitle()} | ${designTitle()}`);
    });

    test("design: gallery of the imprint and the error pages of the proxy", async ({ page }) => {
      skipUnlessServiceEnabled("design");
      test.skip(!galleryEnabled(), "INFINITO_PLAYWRIGHT_KEEP is not true");
      test.setTimeout(resolveTimeout(600_000));
      await captureDesignGallery(page, views());
    });
  });
};
