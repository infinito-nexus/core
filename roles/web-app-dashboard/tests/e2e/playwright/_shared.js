const { expect } = require("./fixtures/onion-test");
const { resolveTimeout } = require("./timeouts");

const {
  OIDC_LOGIN_READY_FLAG,
  gotoOnion,
  normalizeBaseUrl,
  requireDotenvValue,
} = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { isServiceEnabled, skipUnlessServiceEnabled } = require("./service-gating");

const dashboardJsBaseUrl = normalizeBaseUrl(process.env.DASHBOARD_JS_BASE_URL || "");
const matomoBaseUrl = normalizeBaseUrl(requireDotenvValue(process.env.MATOMO_BASE_URL, "MATOMO_BASE_URL"));

async function beforeEach({ page }) {
  await page.setViewportSize({ width: 1440, height: 1100 });

  expect(dashboardJsBaseUrl, "DASHBOARD_JS_BASE_URL must be set in the Playwright env file").toBeTruthy();
  expect(matomoBaseUrl, "MATOMO_BASE_URL must be set in the Playwright env file").toBeTruthy();

  await forgetSessions(page.context());
}

function attachDiagnostics(page) {
  const consoleErrors = [];
  const pageErrors = [];
  const responses = [];

  page.on("console", (message) => {
    if (message.type() === "error") {
      const location = message.location();
      consoleErrors.push({
        text: message.text(),
        url: location.url || "",
        lineNumber: location.lineNumber,
        columnNumber: location.columnNumber,
      });
    }
  });

  page.on("pageerror", (error) => {
    pageErrors.push(String(error));
  });

  page.on("response", (response) => {
    responses.push({
      url: response.url(),
      status: response.status(),
      resourceType: response.request().resourceType(),
    });
  });

  return { consoleErrors, pageErrors, responses };
}

function formatConsoleError(record) {
  if (!record || typeof record === "string") {
    return String(record || "");
  }
  if (!record.url) {
    return record.text;
  }
  return `${record.text} (${record.url}:${record.lineNumber}:${record.columnNumber})`;
}

function formatConsoleErrors(records) {
  return records.map((record) => formatConsoleError(record)).join("\n");
}

function isMatomoConsoleNoise(record) {
  if (!record) {
    return false;
  }
  const text = typeof record === "string" ? record : record.text || "";
  const url = typeof record === "string" ? "" : record.url || "";
  return (
    url.startsWith(matomoBaseUrl) ||
    /matomo/i.test(text) ||
    /_pk_(id|ses)\./i.test(text) ||
    /There was an error setting cookie/i.test(text) ||
    /Can't write cookie on domain/i.test(text)
  );
}

function isKeycloak3pCookieNoise(record) {
  if (!record) {
    return false;
  }
  const text = typeof record === "string" ? record : record.text || "";
  const url = typeof record === "string" ? "" : record.url || "";
  return (
    /\/3p-cookies\//.test(url) ||
    /requestStorageAccess/i.test(text) ||
    (/rejected because it is in a cross-site context/i.test(text) &&
      /\/protocol\/openid-connect\//.test(`${url} ${text}`))
  );
}

function expectNoUnexpectedDiagnostics(
  diagnostics,
  { ignoreMatomoConsoleNoise = false } = {}
) {
  expect(diagnostics.pageErrors, `Unexpected page errors: ${diagnostics.pageErrors.join("\n")}`).toEqual([]);
  let unexpectedConsoleErrors = diagnostics.consoleErrors.filter(
    (record) => !isKeycloak3pCookieNoise(record)
  );
  if (ignoreMatomoConsoleNoise) {
    unexpectedConsoleErrors = unexpectedConsoleErrors.filter((record) => !isMatomoConsoleNoise(record));
  }
  expect(
    unexpectedConsoleErrors,
    `Unexpected console errors: ${formatConsoleErrors(unexpectedConsoleErrors)}`
  ).toEqual([]);
}

async function waitForDashboardReady(page) {
  await expect(page.locator("main#main")).toBeVisible({ timeout: resolveTimeout(60_000) });
  await expect(page.locator("header.header")).toBeVisible({ timeout: resolveTimeout(60_000) });
  await expect(page.locator("#navbar_logo img")).toBeVisible({ timeout: resolveTimeout(60_000) });
  if (isServiceEnabled("sso")) {
    await expect
      .poll(() => page.evaluate((flag) => window[flag] === true, OIDC_LOGIN_READY_FLAG), {
        timeout: resolveTimeout(60_000),
        message: `Expected oidc.js to finish its Keycloak init (window.${OIDC_LOGIN_READY_FLAG}) and settle the header's Login/Account entries`,
      })
      .toBe(true);
  }
}

/**
 * Args:
 *   page: a page showing the dashboard.
 * Returns: the dashboard data port-ui embeds (cards with key and folders;
 *   folders by path), or null when the page has none.
 */
async function dashboardData(page) {
  return page.evaluate(() => {
    const block = document.getElementById("portui-dashboard-data");
    return block ? JSON.parse(block.textContent) : null;
  });
}

/**
 * Args:
 *   page: a page showing the dashboard.
 *   id: the application id of the card to show.
 * Opens the first folder holding the card, so its tile is visible in the
 * folder view; leaves the page alone when the card sits at the top level.
 */
async function revealCard(page, id) {
  const data = await dashboardData(page);
  const card = data ? data.cards.find((entry) => entry.key === id) : null;
  if (card && card.folders.length > 0) {
    await gotoOnion(page, `/?folder=${encodeURIComponent(card.folders[0])}`, { waitUntil: "domcontentloaded" });
    await waitForDashboardReady(page);
  }
}

/**
 * Args:
 *   page: a page showing the dashboard with an embedded page.
 *   embedded: the URL or host the iframe shows, for the failure message.
 * Passes once the iframe shows a document of a web server. A page whose
 *   frame-ancestors or X-Frame-Options refuse the dashboard leaves Chromium's
 *   error document in the iframe, and in Firefox a frame without a URL whose
 *   evaluate() never returns.
 */
async function expectFrameLoaded(page, embedded) {
  const iframe = page.locator("#main iframe").first();
  await expect(async () => {
    const frame = await (await iframe.elementHandle()).contentFrame();
    expect(frame?.url(), `Expected ${embedded} to load in the dashboard's iframe`).toMatch(/^https?:/);
  }).toPass({ timeout: resolveTimeout(30_000) });
}

async function waitForResourceResponse(records, partialUrl, label) {
  await expect
    .poll(
      () =>
        records.some((record) => record.url.includes(partialUrl) && record.status >= 200 && record.status < 400),
      {
        timeout: resolveTimeout(60_000),
        message: `Expected ${label} to load successfully (${partialUrl})`,
      }
    )
    .toBe(true);
}

module.exports = {
  env: {
    dashboardJsBaseUrl,
    matomoBaseUrl,
  },
  isServiceEnabled,
  skipUnlessServiceEnabled,
  beforeEach,
  attachDiagnostics,
  expectNoUnexpectedDiagnostics,
  dashboardData,
  revealCard,
  expectFrameLoaded,
  waitForDashboardReady,
  waitForResourceResponse,
};
