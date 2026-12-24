const { test, expect } = require("@playwright/test");
const {
  apiGetOnion,
  assertCspResponseHeader,
  gotoOnion,
  installCspViolationObserver,
  normalizeBaseUrl,
  parseStrictBoolean,
  requireDotenvValue,
} = require("./personas");
const { isServiceEnabled } = require("./service-gating");
const { EVAL_PROBE, INLINE_DATA, expectOnlyKnownBlocks } = require("./_shared");

const baseUrl = normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL"));
const slug = requireDotenvValue(process.env.STATUS_PAGE_SLUG, "STATUS_PAGE_SLUG");
const title = requireDotenvValue(process.env.STATUS_PAGE_TITLE, "STATUS_PAGE_TITLE");
const monitorName = requireDotenvValue(process.env.MONITOR_NAME, "MONITOR_NAME");
const watched = requireDotenvValue(process.env.WATCHED_DOMAINS, "WATCHED_DOMAINS").split(",");
const DATA = [`/api/status-page/${slug}`, `/api/status-page/heartbeat/${slug}`];
const PRIVATE_ADDRESS = /\b(?:10\.\d+|127\.\d+|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+\b/;

test.use({ ignoreHTTPSErrors: true });

async function showsEveryAppWithoutAddress(page) {
  await installCspViolationObserver(page);
  assertCspResponseHeader(await gotoOnion(page, `${baseUrl}/status/${slug}`), "status page");
  await expect(page.getByRole("heading", { name: title }).first()).toBeVisible();
  await expect
    .poll(() => page.getByTestId("monitor").count(), { message: "every watched app has its line" })
    .toBeGreaterThanOrEqual(watched.length);
  await expect(page.getByTestId("monitor-name").filter({ hasText: monitorName }).first()).toBeVisible();

  const app = page.locator("#app");
  const links = await app.locator("a[href]").evaluateAll((found) => found.map(({ href }) => href));
  const data = [];
  for (const path of DATA) {
    const response = await apiGetOnion(page.request, `${baseUrl}${path}`);
    expect(response.status(), path).toBe(200);
    data.push(await response.text());
  }
  const answers = [await app.innerText(), links.join(" "), ...data];
  const own = new URL(baseUrl).hostname;
  for (const domain of watched.filter((name) => name !== own)) {
    for (const answer of answers) expect(answer, `the page keeps ${domain} to itself`).not.toContain(domain);
  }
  for (const answer of answers) expect(answer, "the page names no internal address").not.toMatch(PRIVATE_ADDRESS);
  const { publicGroupList } = JSON.parse(data[0]);
  const withAddress = publicGroupList.flatMap(({ monitorList }) => monitorList).filter(({ url }) => url);
  expect(withAddress, "no monitor carries the address it asks").toEqual([]);
  if (isServiceEnabled("design") && process.env.DESIGN_LOGO_URL) {
    const logo = requireDotenvValue(process.env.DESIGN_LOGO_URL, "DESIGN_LOGO_URL");
    await expect(page.locator(`img[src$="${logo}"]`).first()).toBeVisible();
  }
  await expectOnlyKnownBlocks(page, [EVAL_PROBE, INLINE_DATA]);
}

async function isRefused(request) {
  for (const path of [`/status/${slug}`, ...DATA]) {
    const response = await apiGetOnion(request, `${baseUrl}${path}`, { maxRedirects: 0 });
    expect([302, 401, 403], `${path} answers ${response.status()}`).toContain(response.status());
  }
}

test("guest: the status page opens without sign-in only when the setting says so", async ({ page, request }) => {
  if (parseStrictBoolean(process.env.STATUS_PAGE_PUBLIC, "STATUS_PAGE_PUBLIC")) {
    await showsEveryAppWithoutAddress(page);
  } else {
    await isRefused(request);
  }
});
