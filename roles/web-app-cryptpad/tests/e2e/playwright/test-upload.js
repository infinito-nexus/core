const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");
const { application, destroyDocument, env, openLocalAdministrator, signOut, visit } = require("./_shared");

const PICTURE = {
  name: "beaver.png",
  mimeType: "image/png",
  buffer: Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
    "base64"
  ),
};

async function upload(page) {
  await gotoOnion(page, `${env.baseUrl}/file/`);
  const app = application(page);
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser", { timeout: resolveTimeout(60_000) }),
    app.locator("button[for='cp-app-file-upfile']").click({ timeout: resolveTimeout(60_000) }),
  ]);
  await chooser.setFiles(PICTURE);
  await app.locator(".alertify button.ok, .alertify button.primary").first().click({ timeout: resolveTimeout(30_000) });
  return app.locator(".cp-fileupload-table-link[href]").first();
}

async function expectPictureElsewhere(browser, address) {
  const second = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const reader = await second.newPage();
    await visit(reader, address, env.administrator);
    const picture = application(reader).locator("media-tag img");
    await expect(picture, "a second browser gets the picture through the proxy").toBeVisible({
      timeout: resolveTimeout(60_000),
    });
    expect(await picture.evaluate((image) => image.naturalWidth), "the picture is whole").toBe(1);
  } finally {
    await second.close();
  }
}

test("administrator: an uploaded picture shows in a second browser", async ({ browser, page }) => {
  test.setTimeout(resolveTimeout(300_000)); // the local sign-in, the upload and a second sign-in

  await openLocalAdministrator(page);
  const link = await upload(page);
  const address = new URL(await link.getAttribute("href", { timeout: resolveTimeout(60_000) }), env.baseUrl);
  const [viewer] = await Promise.all([
    page.waitForEvent("popup", { timeout: resolveTimeout(60_000) }),
    link.click({ timeout: resolveTimeout(30_000) }),
  ]);
  try {
    await expectPictureElsewhere(browser, address.href);
  } finally {
    await destroyDocument(viewer);
  }

  await gotoOnion(viewer, `${env.baseUrl}/drive/`);
  await signOut(viewer);
  expect(new URL(page.url()).origin, "the other tab does not follow to the platform's sign-out").toBe(
    new URL(env.baseUrl).origin
  );
});
