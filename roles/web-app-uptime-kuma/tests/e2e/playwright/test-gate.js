const { test, expect } = require("@playwright/test");
const {
  apiGetOnion,
  normalizeBaseUrl,
  parseStrictBoolean,
  requireDotenvValue,
} = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");

const baseUrl = normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL"));
const gateHeader = requireDotenvValue(process.env.GATE_HEADER, "GATE_HEADER");
const FORGED = { [gateHeader]: "forged" };

test.use({ ignoreHTTPSErrors: true });

test("guest: a forged gate header opens no protected address, at the proxy or, without its sign-in, in the app", async ({ request }) => {
  for (const path of ["/metrics", "/status/internal", "/api/status-page/internal", "/api/badge/1/status"]) {
    const response = await apiGetOnion(request, `${baseUrl}${path}`, { headers: FORGED, maxRedirects: 0 });
    expect([302, 401, 403], `${path} answers ${response.status()}`).toContain(response.status());
  }
});

test("guest: an address that only looks public does not open the app's interface", async ({ request }) => {
  skipUnlessServiceEnabled("sso");
  test.skip(
    !parseStrictBoolean(process.env.STATUS_PAGE_PUBLIC, "STATUS_PAGE_PUBLIC"),
    "STATUS_PAGE_PUBLIC=false, so the proxy opens no address at all",
  );
  const disguised = `${baseUrl}/socket.io/..%2Fassets/?EIO=4&transport=polling`;
  const handshake = await apiGetOnion(request, disguised, { headers: FORGED, maxRedirects: 0 });
  expect(handshake.status(), "the app itself refuses what the proxy takes for a public address").toBe(400);
});
