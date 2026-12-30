const { gunzipSync } = require("node:zlib");
const { test, expect } = require("@playwright/test");
const { gotoOnion } = require("./personas");
const { env } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("source: the footer hands out the source of the running version", async ({ page }) => {
  await gotoOnion(page, `${env.appBaseUrl}/signin`, { waitUntil: "domcontentloaded" });
  const target = await page.locator("#root").getByRole("link", { name: "Source code" }).getAttribute("href");
  const response = await page.request.get(new URL(target, page.url()).href);
  expect(response.status()).toBe(200);
  const archive = gunzipSync(await response.body());
  expect(archive.subarray(257, 262).toString(), "the download MUST be a whole tar archive").toBe("ustar");
});
