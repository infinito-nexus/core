const { expect } = require("@playwright/test");
const { decodeDotenvQuotedValue, gotoOnion, performKeycloakLoginForm } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const MODES = ["light", "dark"];
const NAV_COLLAPSED_BELOW = 993;
const INPUT = "#textarea1";
const OUTPUT = "#textarea2";
const CARD_LINK = "#app .card .card-action a";
const CODE = ".code-box pre.code";
const SWAGGER = "#swagger-ui";
const TAG = `${SWAGGER} .opblock-tag`;
const EXECUTE = `${SWAGGER} .btn.execute`;
const RESPONSE_CODE = `${SWAGGER} .live-responses-table .microlight`;
const HELD_ROUTES = ["**/translate", "**/detect", "**/frontend/settings"];
const HOLD_MS = 8_000;
const TRADEMARK_TEXT =
  "This website might be in violation of our trademark guidelines: https://github.com/LibreTranslate/LibreTranslate/blob/main/TRADEMARK.md";
const SHORT = "The quick brown fox jumps over the lazy dog.";
const GERMAN = "Der schnelle braune Fuchs springt über den faulen Hund.";
const LONG = Array.from(
  { length: 4 },
  () => `${SHORT} A translation service keeps every text on its own server.`,
).join("\n\n");
const TRANSLATION = { alternatives: ["Der flinke braune Fuchs springt über den trägen Hund."], translatedText: GERMAN };
const DETECTION = {
  alternatives: [],
  detectedLanguage: { confidence: 97, language: "de" },
  translatedText: SHORT,
};
const DETECTED = [{ confidence: 97, language: "en" }];
const MISSING_TEXT = { error: "Invalid request: missing q parameter" };
const LANGUAGES = [
  { code: "en", name: "English", targets: ["de", "en"] },
  { code: "de", name: "German", targets: ["de", "en"] },
];
const MODELS_ARROW = `${SWAGGER} section.models h4 svg`;
const DOCS_LOGO = `${SWAGGER} .topbar a.link img`;
const DOCS_LOGO_WIDTH_AT_390 = 131;
const DOCS_LOGO_TOLERANCE = 12;
const EMPTY_FORM = "/?lang=en&source=en&target=de";
const ROLE_SHEET = "link[href*='/roles/web-svc-libretranslate/'][href*='style.css']";
const COLOR_PROPERTY =
  /^(?:--[\w-]+|(?:[a-z-]*-)?color|background(?:-image)?|fill|stroke|box-shadow|text-shadow|border(?:-(?:top|right|bottom|left))?|outline|column-rule|(?:-webkit-)?mask(?:-image)?)$/;

function base() {
  return decodeDotenvQuotedValue(process.env.LIBRETRANSLATE_BASE_URL).replace(/\/$/, "");
}

function designTitle() {
  return decodeDotenvQuotedValue(process.env.DESIGN_TITLE);
}

function designLogoUrl() {
  return decodeDotenvQuotedValue(process.env.DESIGN_LOGO_URL);
}

function designFaviconUrl() {
  return decodeDotenvQuotedValue(process.env.DESIGN_FAVICON_URL);
}

async function fresh(page) {
  await page.addInitScript(() => {
    try {
      window.localStorage.removeItem("scheme");
    } catch (error) {
      void error;
    }
  });
}

/**
 * Args:
 *   page: Playwright page.
 *   path: route below the base URL, with its query string.
 */
async function visit(page, path) {
  const target = `${base()}${path}`;
  await gotoOnion(page, target);
  if (page.url().includes("openid-connect/auth")) {
    await performKeycloakLoginForm(
      page,
      decodeDotenvQuotedValue(process.env.ADMIN_USERNAME),
      decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
    );
    await expect.poll(() => page.url(), { timeout: resolveTimeout(60_000) }).toContain(base());
    if (page.url() !== target) await gotoOnion(page, target);
  }
}

async function loaded(page) {
  await page.waitForFunction(() => window._vueApp && window._vueApp.loading === false, null, {
    timeout: resolveTimeout(60_000),
  });
}

async function appReady(page) {
  await loaded(page);
  if (await page.evaluate(() => window._vueApp.error !== "")) {
    await page.locator(CARD_LINK).click({ timeout: resolveTimeout(10_000) });
  }
  await page.locator(INPUT).waitFor({ state: "visible", timeout: resolveTimeout(20_000) });
}

async function openApp(page, path = "/?lang=en") {
  await visit(page, path);
  await appReady(page);
}

/**
 * Args:
 *   page: Playwright page that shows the translation form.
 *   text: text typed into the source field.
 *   answer: body the browser returns for /translate.
 */
async function translate(page, text, answer = TRANSLATION) {
  await page.unroute("**/translate");
  await page.route("**/translate", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(answer) }),
  );
  await page.locator(INPUT).fill(text);
  await page.waitForFunction(
    () => window._vueApp.loadingTranslation === false && window._vueApp.translatedText !== "",
    null,
    { timeout: resolveTimeout(30_000) },
  );
}

async function showCard(page, text) {
  await loaded(page);
  await page.evaluate((message) => {
    if (window._vueApp.error === "") window._vueApp.error = message;
  }, text);
  await page.locator(CARD_LINK).waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
}

function collapsed(page) {
  return page.viewportSize().width < NAV_COLLAPSED_BELOW;
}

async function openNavigation(page) {
  if (!collapsed(page)) return;
  await page.locator("button.sidenav-trigger").click({ timeout: resolveTimeout(10_000) });
  await page.waitForFunction(
    () => {
      const panel = document.querySelector("#nav-mobile");
      return panel.getBoundingClientRect().left === 0 && panel.getAnimations().length === 0;
    },
    null,
    { timeout: resolveTimeout(10_000) },
  );
}

async function closeNavigation(page) {
  if (!collapsed(page)) return;
  await page.locator(".sidenav-overlay").click({ position: { x: 370, y: 400 }, timeout: resolveTimeout(10_000) });
  await page.waitForFunction(() => document.querySelector("#nav-mobile").getBoundingClientRect().right <= 0, null, {
    timeout: resolveTimeout(10_000),
  });
}

async function storedScheme(page) {
  return page.evaluate(() => window.localStorage.getItem("scheme"));
}

async function effectiveScheme(page) {
  return page.evaluate(
    () =>
      window.localStorage.getItem("scheme") ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
  );
}

async function pickScheme(page, target) {
  if ((await effectiveScheme(page)) === target) return;
  await openNavigation(page);
  await page.locator(".change-theme a:visible").first().click({ timeout: resolveTimeout(10_000) });
  await expect.poll(() => effectiveScheme(page), { timeout: resolveTimeout(10_000) }).toBe(target);
  await closeNavigation(page);
}

async function hold(page, pattern) {
  await page.route(pattern, (route) => {
    setTimeout(() => route.continue().catch(() => {}), HOLD_MS);
  });
}

async function release(page) {
  for (const pattern of HELD_ROUTES) await page.unroute(pattern);
}

async function docsReady(page) {
  await page.locator(TAG).first().waitFor({ state: "visible", timeout: resolveTimeout(180_000) });
}

async function openDocs(page) {
  await visit(page, "/docs/");
  await docsReady(page);
}

async function expandOperation(page, method) {
  const block = page.locator(`${SWAGGER} .opblock.opblock-${method}`).first();
  await block.locator(".opblock-summary").click({ timeout: resolveTimeout(10_000) });
  await block.locator(".opblock-body").waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
  return block;
}

async function tryOut(page, method) {
  const block = await expandOperation(page, method);
  await block.locator(".try-out__btn").click({ timeout: resolveTimeout(10_000) });
  await block.locator(".btn.execute").waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
  return block;
}

async function execute(page, method) {
  const block = await tryOut(page, method);
  await block.locator(".btn.execute").click({ timeout: resolveTimeout(10_000) });
  await block.locator(".live-responses-table").waitFor({ state: "visible", timeout: resolveTimeout(60_000) });
  return block;
}

function appView(name, path, prepare) {
  return {
    name,
    url: `${base()}${path}`,
    prepare: async (page) => {
      await release(page);
      await appReady(page);
      if (prepare) await prepare(page);
    },
  };
}

function rawView(name, path, prepare) {
  return {
    name,
    url: `${base()}${path}`,
    prepare: async (page) => {
      await release(page);
      await prepare(page);
    },
  };
}

function docsView(name, prepare) {
  return rawView(name, "/docs/", async (page) => {
    await docsReady(page);
    if (prepare) await prepare(page);
  });
}

module.exports = {
  MODES,
  INPUT,
  OUTPUT,
  CARD_LINK,
  CODE,
  SWAGGER,
  TAG,
  EXECUTE,
  RESPONSE_CODE,
  TRADEMARK_TEXT,
  SHORT,
  GERMAN,
  LONG,
  DETECTION,
  DETECTED,
  MISSING_TEXT,
  LANGUAGES,
  MODELS_ARROW,
  DOCS_LOGO,
  DOCS_LOGO_WIDTH_AT_390,
  DOCS_LOGO_TOLERANCE,
  EMPTY_FORM,
  ROLE_SHEET,
  COLOR_PROPERTY,
  base,
  designTitle,
  designLogoUrl,
  designFaviconUrl,
  fresh,
  visit,
  openApp,
  translate,
  showCard,
  openNavigation,
  storedScheme,
  pickScheme,
  hold,
  openDocs,
  expandOperation,
  tryOut,
  execute,
  appView,
  rawView,
  docsView,
};
