const { test, expect } = require("@playwright/test");
const { gotoOnion, normalizeUrl, readEnv } = require("./personas");
const { checksNativeEntry, generatedTopic, setBeforeConsent, undeclared } = require("./legal-check");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

const SETTLE_MS = 15_000;
const ACCEPTED = 202;
const BUILD_MS = 5_300_000;

function facts() {
  const raw = readEnv("LEGAL_CHECK_JSON");
  return raw ? JSON.parse(raw) : null;
}

async function openStart(page, baseUrl) {
  await page.context().clearCookies();
  const response = await gotoOnion(page, baseUrl, { waitUntil: "domcontentloaded" });
  if (response.status() === ACCEPTED) {
    const budget = resolveTimeout(BUILD_MS);
    test.setTimeout(test.info().timeout + budget);
    await expect
      .poll(async () => (await page.request.get(baseUrl)).status(), {
        message: `${baseUrl} must finish the build it answers ${ACCEPTED} for`,
        timeout: budget,
        intervals: [5_000],
      })
      .not.toBe(ACCEPTED);
    await gotoOnion(page, baseUrl, { waitUntil: "domcontentloaded" });
  }
  await page
    .waitForLoadState("networkidle", { timeout: resolveTimeout(SETTLE_MS) })
    .catch((err) => {
      if (err.name !== "TimeoutError") throw err;
    });
}

async function linksOf(locator) {
  return locator.evaluateAll((anchors) =>
    anchors.filter((a) => a.offsetParent !== null).map((a) => a.href),
  );
}

async function heldItems(page) {
  const cookies = (await page.context().cookies()).map((cookie) => ({ name: cookie.name, kind: "cookie" }));
  const storage = await page.evaluate(() => {
    const keys = (area, kind) => Object.keys(area).map((name) => ({ name, kind }));
    return [...keys(window.localStorage, "local_storage"), ...keys(window.sessionStorage, "session_storage")];
  });
  return [...cookies, ...storage];
}

test.describe("legal framework", () => {
  test("legal: the native entry is visible on the start page and leads to a generated page", async ({ page }) => {
    const spec = facts();
    const baseUrl = normalizeUrl(process.env.APP_BASE_URL);
    test.skip(!spec || !baseUrl, "no legal facts or no public surface");
    test.skip(!checksNativeEntry(spec.route), `route ${spec.route} has no native entry to check`);
    test.skip(spec.entries.length === 0, "the legal role renders no page on this host");
    test.setTimeout(resolveTimeout(120_000));
    await openStart(page, `${baseUrl}${spec.page}`);

    let hrefs;
    if (spec.route === "selector") {
      const place = page.locator(spec.selector);
      expect(await place.count(), `the declared selector ${spec.selector} matches nothing on the start page`).toBeGreaterThan(0);
      hrefs = await linksOf(place.locator("a[data-infinito-legal]"));
    } else if (spec.route === "redirect") {
      const own = Object.values(spec.paths);
      hrefs = (await linksOf(page.locator("a[href]"))).filter((href) => own.includes(new URL(href).pathname));
    } else {
      hrefs = (await linksOf(page.locator("a[href]"))).filter((href) => generatedTopic(href, spec.entries));
    }
    expect(hrefs.length, `no visible legal entry of route ${spec.route} on the start page`).toBeGreaterThan(0);

    await gotoOnion(page, hrefs[0], { waitUntil: "domcontentloaded" });
    expect(generatedTopic(page.url(), spec.entries), `the entry ${hrefs[0]} must lead to a generated legal page`).not.toBe("");
  });

  test("legal: the browser holds only declared cookies and storage keys", async ({ page }) => {
    const spec = facts();
    const baseUrl = normalizeUrl(process.env.APP_BASE_URL);
    test.skip(readEnv("LEGAL_STORAGE_CHECK").toLowerCase() !== "true", "LEGAL_STORAGE_CHECK is not true");
    test.skip(!spec || !baseUrl, "no legal facts or no public surface");
    test.setTimeout(resolveTimeout(120_000));
    await openStart(page, baseUrl);

    const held = await heldItems(page);
    const unknown = undeclared(held, spec.storage);
    expect(unknown, `undeclared cookies or storage keys:\n${unknown.join("\n")}`).toEqual([]);
    const early = setBeforeConsent(held.filter((item) => item.kind === "cookie"), spec.storage, spec.consent);
    expect(early, `cookies of a category that needs consent before consent:\n${early.join("\n")}`).toEqual([]);
  });
});
