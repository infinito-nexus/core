const { test, expect } = require("@playwright/test");
const { decodeDotenvQuotedValue } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const EXPENSIVE_PATHS = [
  "/visitor/unknown/commits/branch/main",
  "/visitor/unknown/src/branch/main/README.md",
  "/visitor/unknown/issues",
];

exports.register = function (shared) {
  const base = shared.env.gitEaBaseUrl.replace(/\/$/, "");

  test("guest: pages that cost much lead to the sign-in, the start page stays open", async ({ request }) => {
    test.skip(
      decodeDotenvQuotedValue(process.env.GITEA_REQUIRE_SIGNIN_VIEW) !== "expensive",
      "the inventory opens the expensive pages to visitors or closes every page",
    );
    test.skip(Boolean(shared.checkPage), "a visitor without a pass meets the check page before Gitea answers");
    for (const path of EXPENSIVE_PATHS) {
      const response = await request.get(`${base}${path}`, { maxRedirects: 0, timeout: resolveTimeout(30_000) });
      expect(response.status(), `${path} must send a visitor to the sign-in`).toBe(303);
      expect(new URL(response.headers().location, base).pathname).toBe("/user/login");
    }
    const start = await request.get(`${base}/`, { maxRedirects: 0, timeout: resolveTimeout(30_000) });
    expect(start.status(), "the start page must stay open to visitors").toBe(200);
  });
};
