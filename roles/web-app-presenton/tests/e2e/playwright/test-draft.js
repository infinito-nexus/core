const fs = require("node:fs");
const { test, expect } = require("@playwright/test");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { attachDiagnostics, expectNoCspViolations, gotoOnion, installCspViolationObserver } = require("./personas");
const { env, removePresentation, signIn, unzip, watchForeignHosts } = require("./_shared");

const MOCK_SENTENCE = "The mock model answers every question with this one sentence";

test.use({ ignoreHTTPSErrors: true });

test("administrator: a few sentences become a presentation file that opens", async ({ page }) => {
  skipUnlessServiceEnabled("mock");
  test.setTimeout(resolveTimeout(300_000)); // slowest step: the export, which renders every slide in a browser of its own

  const diagnostics = attachDiagnostics(page);
  await installCspViolationObserver(page);
  await signIn(page, env.adminUsername, env.adminPassword);
  const foreignHosts = watchForeignHosts(page.context());

  await gotoOnion(page, `${env.appBaseUrl}/upload`, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Skip guide" }).click();
  await page.locator("textarea").first().fill("Our choir needs three new voices before the summer concert.");
  await page.getByRole("button", { name: "Generate presentation" }).click();
  await page.getByText("Standard", { exact: true }).first().click();
  await page.getByRole("button", { name: /^continue/i }).click();
  await page.waitForURL(/\/presentation\?/);
  const id = new URL(page.url()).searchParams.get("id");

  try {
    await expect(page.getByText(MOCK_SENTENCE).first(), "the slide must show what the model wrote").toBeVisible({
      timeout: resolveTimeout(60_000),
    });
    await page.getByRole("button", { name: "Export", exact: true }).click();
    const [download] = await Promise.all([
      page.waitForEvent("download", { timeout: resolveTimeout(120_000) }),
      page.getByRole("button", { name: "PPTX", exact: true }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/\.pptx$/);

    const entries = unzip(fs.readFileSync(await download.path()));
    expect([...entries.keys()], "a PPTX file must carry its parts list and its first slide").toEqual(
      expect.arrayContaining(["[Content_Types].xml", "ppt/presentation.xml", "ppt/slides/slide1.xml"]),
    );
    expect(entries.get("ppt/slides/slide1.xml").toString("utf8")).toContain(MOCK_SENTENCE);

    await expectNoCspViolations(page, diagnostics, "from the prompt to the download");
    expect(foreignHosts(), "no part of the text may leave for a foreign host").toEqual([]);
  } finally {
    await removePresentation(page, id);
  }
});
