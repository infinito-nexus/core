const { test, expect } = require("@playwright/test");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { env, PRESENTATIONS, callApi, removePresentation, signIn, unzip } = require("./_shared");

const OWN_PICTURE = "http://127.0.0.1/static/images/replaceable_template_image.png";
const NEIGHBOUR_PICTURE = "http://presenton/static/images/placeholder.jpg";

test.use({ ignoreHTTPSErrors: true });

/**
 * Args:
 *   data: address of the picture.
 *   x: left edge on the slide.
 *
 * Returns:
 *   The picture as an element of a Presenton slide.
 */
const picture = (data, x) => ({
  type: "image",
  name: data,
  data,
  position: { x, y: 100 },
  size: { width: 200, height: 200 },
  fit: "cover",
  decorative: false,
  is_icon: false,
});

test("administrator: a PPTX export takes no picture from another host", async ({ page }) => {
  skipUnlessServiceEnabled("mock");
  test.setTimeout(resolveTimeout(240_000)); // slowest step: the export, which renders every slide in a browser of its own

  await signIn(page, env.adminUsername, env.adminPassword);
  const { json: presentation } = await callApi(page, "POST", `${PRESENTATIONS}/create/blank`, {});
  try {
    const [slide] = presentation.slides;
    slide.ui.elements.push(picture(OWN_PICTURE, 100), picture(NEIGHBOUR_PICTURE, 400));
    const updated = await callApi(page, "PATCH", `${PRESENTATIONS}/slide_update`, { slide });
    expect(updated.status, "the slide must take both pictures").toBe(200);

    const exported = await callApi(page, "POST", "/api/export-presentation", { id: presentation.id, title: "pictures", format: "pptx" });
    expect(exported.status, `the export answered ${JSON.stringify(exported.json)}`).toBe(200);
    const file = await page.evaluate(async (path) => {
      const bytes = new Uint8Array(await (await fetch(path)).arrayBuffer());
      return Array.from(bytes);
    }, exported.json.path);

    const pictures = [...unzip(Buffer.from(file)).keys()].filter((name) => /^ppt\/media\/.+\.(png|jpe?g)$/.test(name));
    expect(pictures, "the file must hold the own picture alone").toEqual([expect.stringMatching(/\.png$/)]);
  } finally {
    await removePresentation(page, presentation.id);
  }
});
