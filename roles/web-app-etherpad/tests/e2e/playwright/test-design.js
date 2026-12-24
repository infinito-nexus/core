const { test, expect } = require("@playwright/test");
const {
  assertDesignTokens,
  assertLightAndDark,
  assertReadable,
  assertToken,
  captureDesignGallery,
} = require("./design");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { gotoOnion } = require("./personas");
const { env, newPadName, padText, signIn } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

async function expectTheme(page, theme) {
  const outer = page.frameLocator('iframe[name="ace_outer"]');
  const documents = [page, outer, outer.frameLocator('iframe[name="ace_inner"]')];
  for (const [depth, opened] of documents.entries()) {
    await expect(opened.locator("html"), `Document ${depth} of the pad MUST show the mode of its switch`).toHaveAttribute(
      "data-design-theme",
      theme,
      { timeout: resolveTimeout(30_000) },
    );
  }
}

test("design: the start page and the pad follow the corporate design in light and dark mode", async ({ page }) => {
  skipUnlessServiceEnabled("design");
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(420_000));
  await signIn(page, env.adminUsername, env.adminPassword, "/");
  await assertDesignTokens(page, "Etherpad start page");
  await assertToken(page, "#wrapper", "background-color", "--design-surface-2", "Etherpad start page");
  await assertLightAndDark(page, "#wrapper", "Etherpad start page");
  await assertReadable(page, ["#label", "#button", "#logout", '#go2Name [type="submit"]'], "Etherpad start page");

  const pad = `${env.baseUrl}/p/${newPadName("design")}`;
  for (const colorScheme of ["dark", "light"]) {
    await page.emulateMedia({ colorScheme });
    await gotoOnion(page, pad);
    await padText(page).waitFor({ state: "visible", timeout: resolveTimeout(60_000) });
    await expectTheme(page, colorScheme);
    await assertToken(page, "#editbar", "background-color", "--design-surface-2", `Etherpad pad in ${colorScheme} mode`);
    await assertReadable(page, ["#logout"], `Etherpad pad in ${colorScheme} mode`);
  }
  await page.locator('[data-key="settings"] button').click({ timeout: resolveTimeout(30_000) });
  await page.locator('label[for="options-darkmode"]').click({ timeout: resolveTimeout(30_000) });
  await expectTheme(page, "dark");
  await gotoOnion(page, `${env.baseUrl}/admin/`);
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(page.locator("html"), "The administration has only a light mode").toHaveAttribute(
    "data-design-theme",
    "light",
    { timeout: resolveTimeout(30_000) },
  );
  await page.emulateMedia({ colorScheme: null });

  await captureDesignGallery(page, [
    { name: "start", url: `${env.baseUrl}/` },
    {
      name: "pad",
      url: pad,
      prepare: (opened) => padText(opened).waitFor({ state: "visible", timeout: resolveTimeout(60_000) }),
    },
    { name: "administration", url: `${env.baseUrl}/admin/` },
  ]);
});
