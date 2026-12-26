const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");

const SHIPPED_LIMIT_BYTES = 800_000;
const SIDE_PIXELS = 600;

const open = (page, url) => gotoOnion(page, url, { waitUntil: "domcontentloaded" });

/**
 * Args:
 *   page: any page; draws an opaque picture of random pixels, which no PNG encoder can shrink.
 */
async function noisePicture(page) {
  const base64 = await page.evaluate((side) => {
    const canvas = document.createElement("canvas");
    canvas.width = side;
    canvas.height = side;
    const context = canvas.getContext("2d", { alpha: false });
    const image = context.createImageData(side, side);
    const randomQuota = 65_536;
    for (let start = 0; start < image.data.length; start += randomQuota) {
      crypto.getRandomValues(image.data.subarray(start, start + randomQuota));
    }
    context.putImageData(image, 0, 0);
    return canvas.toDataURL("image/png").split(",")[1];
  }, SIDE_PIXELS);
  return Buffer.from(base64, "base64");
}

/**
 * Args:
 *   page: a page signed in as the owner of the album.
 *   photos: address of the photo page.
 *   name: file name of the picture; nothing happens when the photo page does not show it.
 */
async function deletePicture(page, photos, name) {
  const picture = page.getByAltText(name, { exact: true });
  await open(page, photos);
  if (!(await picture.count())) return;
  await open(page, await picture.evaluate((thumbnail) => thumbnail.closest("a").href));
  await page.locator("#photo-delete-link").click({ timeout: resolveTimeout(30_000) });
  await page.locator("#confirm-submit-button").click({ timeout: resolveTimeout(30_000) });
  await page.waitForURL((url) => !url.pathname.includes("/image/"), { timeout: resolveTimeout(30_000) });
}

exports.register = function (shared) {
  test("administrator: a picture above the limit Friendica ships is stored at its full size", async ({ page }) => {
    shared.skipUnlessServiceEnabled("ldap");
    test.setTimeout(resolveTimeout(300_000));
    const nick = shared.env.adminUsername;
    const photos = `${shared.trimmedBaseUrl()}/profile/${nick}/photos`;
    const name = `noise-${Date.now()}.png`;

    await shared.loginViaFriendica(page, nick, shared.env.adminPassword);
    const buffer = await noisePicture(page);
    expect(buffer.length, "the picture must be above the limit Friendica ships").toBeGreaterThan(SHIPPED_LIMIT_BYTES);

    await open(page, photos);
    await page
      .locator(`a[href$='photos/${nick}/upload']`)
      .filter({ visible: true })
      .first()
      .click({ timeout: resolveTimeout(30_000) });
    try {
      await page.locator("#photos-upload-choose").setInputFiles({ name, mimeType: "image/png", buffer });
      await page.locator("#photos-upload-submit").click({ timeout: resolveTimeout(60_000) });
      const stored = page.getByAltText(name, { exact: true });
      await expect(stored, `Friendica must accept ${buffer.length} bytes`).toBeVisible({
        timeout: resolveTimeout(90_000),
      });

      const size = await stored.evaluate(async (thumbnail) => {
        const full = new Image();
        full.src = thumbnail.src.replace(/-\d(\.\w+)$/, "-0$1");
        await full.decode();
        return [full.naturalWidth, full.naturalHeight];
      });
      expect(size, "Friendica must keep the size of the picture").toEqual([SIDE_PIXELS, SIDE_PIXELS]);
    } finally {
      await deletePicture(page, photos, name).catch((error) => console.warn(`Deleting ${name} failed: ${error}`));
    }
    await shared.friendicaLogout(page);
  });
};
