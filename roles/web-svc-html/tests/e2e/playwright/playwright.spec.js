const { test, expect } = require("@playwright/test");

const {
  apiGetOnion,
  decodeDotenvQuotedValue,
  expectHstsWhenTls,
  ownResponseHeaders,
  gotoOnion,
  normalizeBaseUrl,
  runGuestFlow,
} = require("./personas");
const { forgetSessions } = require("./personas/consent");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

const ROOT_STATUS = [200, 403];
const appBaseUrl = normalizeBaseUrl(process.env.APP_BASE_URL || "");
const canonicalDomain = decodeDotenvQuotedValue(process.env.CANONICAL_DOMAIN || "");
const imprintUrl = decodeDotenvQuotedValue(process.env.IMPRINT_URL || "");
const legalPageUrls = decodeDotenvQuotedValue(process.env.LEGAL_PAGE_URLS || "").split(",").filter(Boolean);

test.beforeEach(async ({ page }) => {
  expect(appBaseUrl, "APP_BASE_URL must be set").toBeTruthy();
  expect(canonicalDomain, "CANONICAL_DOMAIN must be set").toBeTruthy();
  await forgetSessions(page.context());
});

test("html vhost answers under the canonical domain with TLS", async ({ page }) => {
  const response = await gotoOnion(page, `${appBaseUrl}/`);
  expect(response, "Expected a response from the vhost root").toBeTruthy();
  expect(ROOT_STATUS, `the vhost root answered ${response.status()}`).toContain(response.status());
  expect(
    response.url().includes(canonicalDomain),
    `Expected canonical domain "${canonicalDomain}" to back the vhost URL`,
  ).toBe(true);
  const headers = response.headers();
  expect(headers["content-type"] || "", "the vhost root must answer with HTML").toContain("text/html");
  expect(headers["content-security-policy"], "the vhost root must emit a Content-Security-Policy").toBeTruthy();
  expectHstsWhenTls(await ownResponseHeaders(response), appBaseUrl, "html");
});

test("imprint is served as an HTML document", async ({ request }) => {
  test.skip(!imprintUrl, "IMPRINT_URL is empty: web-svc-legal is not deployed");
  const response = await apiGetOnion(request, imprintUrl, { timeout: resolveTimeout(30_000) });
  expect(response.status(), "the imprint must answer 200").toBe(200);
  expect(response.headers()["content-type"] || "", "the imprint must answer with HTML").toContain("text/html");
  expect(await response.text(), "the imprint must carry its heading").toContain("<h1>");
});

const LEGAL_LANGUAGES = [
  { code: "en", accept: "en-US,en;q=0.9" },
  { code: "de", accept: "de-DE,de;q=0.9,en;q=0.5" },
];

for (const language of LEGAL_LANGUAGES) {
  test(`legal pages answer in ${language.code} to Accept-Language and to the switch`, async ({ request }) => {
    test.skip(!legalPageUrls.length, "LEGAL_PAGE_URLS is empty: web-svc-legal is not deployed");
    for (const url of legalPageUrls) {
      const negotiated = await apiGetOnion(request, url, {
        timeout: resolveTimeout(30_000),
        headers: { "Accept-Language": language.accept },
      });
      expect(negotiated.status(), `${url} must answer 200 in ${language.code}`).toBe(200);
      const body = await negotiated.text();
      expect(body, `${url} must be the ${language.code} document`).toContain(`<html lang="${language.code}">`);
      expect(body, `${url} must carry its heading`).toContain("<h1>");

      const other = LEGAL_LANGUAGES.find((entry) => entry.code !== language.code);
      const switched = await apiGetOnion(request, `${url}?lang=${language.code}`, {
        timeout: resolveTimeout(30_000),
        headers: { "Accept-Language": other.accept },
      });
      expect(await switched.text(), `${url}?lang=${language.code} must override Accept-Language`).toContain(
        `<html lang="${language.code}">`,
      );
    }
    const imprint = await apiGetOnion(request, `${imprintUrl}?lang=${language.code}`, { timeout: resolveTimeout(30_000) });
    expect(await imprint.text(), "the imprint must name § 5 DDG").toContain("§ 5 DDG");
  });
}

test("guest: vhost root → never authenticated", async ({ page }) => {
  await runGuestFlow(page);
});

require("./test-design").register();
require("./test-consent").register();
