const { expect } = require("@playwright/test");
const { isServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const CONTROLS = "a[href], button, input, textarea, [contenteditable='true'], [role='button'], [role='textbox']";
const SAMPLE_STEP = 16;

/**
 * Args:
 *   page: the page with the open bar.
 *   strip: the box of the bar.
 *
 * Returns:
 *   The controls of the page that lie under the bar.
 */
function coveredControls(page, strip) {
  return page.evaluate(
    ({ box, controls, step }) => {
      const covered = new Set();
      for (let x = box.x + step / 2; x < box.x + box.width; x += step) {
        for (const element of document.elementsFromPoint(x, box.y + box.height / 2)) {
          const control = element.closest("#infinito-menu") ? null : element.closest(controls);
          if (control) covered.add(control.outerHTML.slice(0, 120));
        }
      }
      return [...covered];
    },
    { box: strip, controls: CONTROLS, step: SAMPLE_STEP },
  );
}

/**
 * Args:
 *   page: the page of a signed-in visitor.
 *   field: the locator of the message field in view.
 */
async function expectFieldAboveOpenBar(page, field) {
  if (!isServiceEnabled("menu")) return;
  const host = page.locator("#infinito-menu");
  await host.locator("button.tab").click();
  await expect
    .poll(
      async () => {
        const [strip, box] = await Promise.all([host.locator("nav").boundingBox(), field.boundingBox()]);
        return Boolean(strip && box) && box.y + box.height <= strip.y;
      },
      { timeout: resolveTimeout(30_000), message: "the message field must end above the open platform bar" },
    )
    .toBe(true);
  await expect
    .poll(async () => coveredControls(page, await host.locator("nav").boundingBox()), {
      timeout: resolveTimeout(30_000),
      message: "the open platform bar must cover no control of the page",
    })
    .toEqual([]);
  await host.locator("button.fold").click();
}

module.exports = { expectFieldAboveOpenBar };
