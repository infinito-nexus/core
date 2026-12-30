const { test, expect } = require("@playwright/test");

const {
  assertDesignTokens,
  assertLightAndDark,
  assertReadable,
  assertToken,
  captureDesignGallery,
  galleryEnabled,
  tokenValue,
} = require("./design");
const { apiGetOnion, decodeDotenvQuotedValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const MODES = ["light", "dark"];
const WEBAPP_TOKENS = {
  "--portal-skin-window": "--design-surface-1",
  "--portal-raw-accent": "--design-primary",
  "--portal-raw-accent-on": "--design-on-primary",
  "--portal-raw-danger": "--design-danger",
};

async function chooseMode(page, mode) {
  await page.evaluate((chosen) => document.documentElement.setAttribute("data-hermes-mode", chosen), mode);
  await expect(page.locator("html")).toHaveAttribute("data-design-theme", mode);
}

exports.register = function (shared) {
  test("design: corporate tokens apply in light and dark mode", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    skipUnlessServiceEnabled("design");
    await shared.openSignIn(page);
    await assertDesignTokens(page, "hermes");
  });

  test("design: sign-in page, primary action and text take the palette", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    skipUnlessServiceEnabled("design");
    await shared.openSignIn(page);
    for (const mode of MODES) {
      await page.emulateMedia({ colorScheme: mode });
      await assertToken(page, "body", "background-color", "--design-surface-1", `sign-in ${mode}`);
      await assertToken(page, "h1", "color", "--design-text", `sign-in ${mode}`);
      await assertToken(page, ".provider-btn", "background-color", "--design-primary", `sign-in ${mode}`);
      await assertToken(page, ".provider-btn", "color", "--design-on-primary", `sign-in ${mode}`);
    }
    await page.emulateMedia({ colorScheme: null });
    await assertLightAndDark(page, ".card", "hermes sign-in");
    await assertReadable(
      page,
      [
        "h1",
        ".subtitle",
        ".provider-btn",
        "footer",
        { selector: ".form-title", optional: true },
        { selector: ".field-label", optional: true },
      ],
      "hermes sign-in",
    );
  });

  test("design: the Webapp takes window, accent and danger from the palette in the mode it shows", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    skipUnlessServiceEnabled("design");
    await shared.signIn(page);
    await expect(page.locator("html"), "the Webapp publishes its mode").toHaveAttribute("data-hermes-mode", /.+/);
    for (const mode of MODES) {
      await chooseMode(page, mode);
      for (const [webappToken, designToken] of Object.entries(WEBAPP_TOKENS)) {
        await expect
          .poll(
            async () =>
              (await tokenValue(page, webappToken, "background-color")) ===
              (await tokenValue(page, designToken, "background-color")),
            { message: `${webappToken} ${mode}`, timeout: resolveTimeout(15_000) },
          )
          .toBe(true);
      }
    }
  });

  test("design: the sign-in page shows the generated logo, the favicon and the configured title", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    skipUnlessServiceEnabled("design");
    const logoUrl = decodeDotenvQuotedValue(process.env.DESIGN_LOGO_URL);
    const title = decodeDotenvQuotedValue(process.env.DESIGN_TITLE);
    test.skip(!logoUrl && !title, "logo and title replacement are disabled for this role");

    await shared.openSignIn(page);
    if (title) await expect(page).toHaveTitle(title);
    if (logoUrl) {
      expect((await apiGetOnion(page.request, logoUrl)).ok(), "the generated logo is published on the CDN").toBe(true);
      await expect(page.locator(".brand")).toHaveCSS("background-image", `url("${logoUrl}")`);
      const favicon = await page.locator("link[rel='icon']").getAttribute("href");
      expect((await apiGetOnion(page.request, favicon)).ok(), "the generated favicon is published on the CDN").toBe(true);
    }
  });

  test("design: gallery of the sign-in page, a talk and the settings", async ({ page }) => {
    skipUnlessServiceEnabled("webui");
    skipUnlessServiceEnabled("design");
    test.skip(!galleryEnabled(), "INFINITO_PLAYWRIGHT_KEEP is not true");
    test.setTimeout(resolveTimeout(900_000)); // slowest step: the pictures of every page in both modes
    const base = shared.env.baseUrl;

    await shared.openSignIn(page);
    await captureDesignGallery(page, [{ name: "login", url: `${base}/login` }]);
    await shared.signIn(page);
    await captureDesignGallery(page, [
      { name: "talk", url: `${base}/`, prepare: (current) => shared.openTalk(current) },
      {
        name: "settings",
        url: `${base}/#/settings?tab=gateway`,
        prepare: (current) =>
          expect(current.getByRole("button", { name: "Sign out", exact: true })).toBeVisible({
            timeout: resolveTimeout(60_000),
          }),
      },
    ]);
  });
};
