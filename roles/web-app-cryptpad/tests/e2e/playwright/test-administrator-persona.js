const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");
const { application, env, leavePlatform, openLocalAdministrator, signOut, visit } = require("./_shared");

test("administrator: the local administrator signs in, opens the administration page and signs out", async ({
  page,
}) => {
  test.setTimeout(resolveTimeout(180_000)); // the local sign-in, which derives the keys from the password

  await openLocalAdministrator(page);

  const answer = await gotoOnion(page, `${env.baseUrl}/admin/`);
  expect(answer.status(), "the administrator passes the gate of the administration page").toBe(200);
  await expect(
    application(page).locator("#cp-sidebarlayout-leftside .cp-sidebarlayout-category").first(),
    "CryptPad accepts the account as its administrator"
  ).toBeVisible({ timeout: resolveTimeout(60_000) });

  await signOut(page);
});

test("administrator: the start page leads to the legal pages of the platform", async ({ page }) => {
  const links = Object.entries(env.legalLinks);
  test.skip(links.length === 0, "the platform renders no legal pages in this round");
  test.setTimeout(resolveTimeout(120_000));

  await visit(page, `${env.baseUrl}/index.html`, env.administrator);
  for (const [topic, address] of links) {
    await expect(page.locator(`a[href="${address}"]`), `the start page links the ${topic}`).toBeVisible({
      timeout: resolveTimeout(60_000),
    });
  }

  await leavePlatform(page);
});
