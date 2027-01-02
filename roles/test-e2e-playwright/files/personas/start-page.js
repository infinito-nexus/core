const { resolveTimeout } = require("../timeouts");

const LOAD_TIMEOUT_MS = 5_000;
const PICTURE_TIMEOUT_MS = 10_000;
const START_PAGE_TIMEOUT_MS = LOAD_TIMEOUT_MS + PICTURE_TIMEOUT_MS;

/**
 * Args:
 *   page: the Playwright page the guest persona opened
 *   picture: path of the PNG from `testInfo.outputPath()`, which stays inside
 *     the container while the run holds spec secrets
 *
 * Returns:
 *   true when the picture was taken, false when the page gave none within
 *   `resolveTimeout(START_PAGE_TIMEOUT_MS)`, which the calling test grants.
 */
async function captureStartPage(page, picture) {
  try {
    await page.waitForLoadState("load", { timeout: resolveTimeout(LOAD_TIMEOUT_MS) }).catch(() => {});
    await page.screenshot({ path: picture, animations: "disabled", timeout: resolveTimeout(PICTURE_TIMEOUT_MS) });
    return true;
  } catch (error) {
    console.warn(`no start page picture: ${error.message.split("\n")[0]}`);
    return false;
  }
}

module.exports = { START_PAGE_TIMEOUT_MS, captureStartPage };
