const { test, expect } = require("@playwright/test");
const { assertLightAndDark, assertReadable, assertToken } = require("./design");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const {
  MODES,
  SWAGGER,
  TAG,
  EXECUTE,
  RESPONSE_CODE,
  LANGUAGES,
  MODELS_ARROW,
  DOCS_LOGO,
  DOCS_LOGO_WIDTH_AT_390,
  DOCS_LOGO_TOLERANCE,
  base,
  designLogoUrl,
  fresh,
  openApp,
  pickScheme,
  openDocs,
  expandOperation,
  execute,
} = require("./_shared");

exports.register = function () {
  test("design: the API documentation takes the tokens and its primary action is readable", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await openDocs(page);
    await page.route("**/languages", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(LANGUAGES) }),
    );
    await execute(page, "get");
    for (const mode of MODES) {
      await page.emulateMedia({ colorScheme: mode });
      const label = `libretranslate docs ${mode}`;
      await assertToken(page, "body", "background-color", "--design-surface-1", label);
      await assertToken(page, `${SWAGGER} .info .title`, "color", "--design-text", label);
      await assertToken(page, `${SWAGGER} .topbar`, "background-color", "--design-frame", label);
      await assertToken(page, EXECUTE, "background-color", "--design-primary", label);
      await assertToken(page, EXECUTE, "color", "--design-on-primary", label);
      await assertToken(page, TAG, "border-bottom-color", "--design-border", label);
      await assertToken(page, RESPONSE_CODE, "background-color", "--design-surface-3", label);
      await assertToken(page, RESPONSE_CODE, "color", "--design-text", label);
    }
    await page.emulateMedia({ colorScheme: null });
    await assertLightAndDark(page, `${SWAGGER} .info`, "libretranslate docs");
    await assertReadable(
      page,
      [
        `${SWAGGER} .info .title`,
        `${SWAGGER} .info .title small pre`,
        TAG,
        `${SWAGGER} .opblock-summary-path`,
        `${SWAGGER} .opblock-post .opblock-summary-method`,
        `${SWAGGER} .opblock-get .opblock-summary-method`,
        `${SWAGGER} .opblock-section-header h4`,
        `${SWAGGER} .btn.try-out__btn`,
        `${SWAGGER} .topbar .download-url-button`,
        EXECUTE,
        RESPONSE_CODE,
        `${RESPONSE_CODE} span[style]`,
      ],
      "libretranslate docs",
    );
  });

  test("design: the collapse arrow of the models header takes the text token in both modes", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await openDocs(page);
    await page.locator(MODELS_ARROW).first().scrollIntoViewIfNeeded({ timeout: resolveTimeout(10_000) });
    for (const mode of MODES) {
      await page.emulateMedia({ colorScheme: mode });
      await assertToken(page, MODELS_ARROW, "fill", "--design-text", `libretranslate docs models ${mode}`);
    }
    await page.emulateMedia({ colorScheme: null });
    await assertLightAndDark(page, `${SWAGGER} section.models h4`, "libretranslate docs models");
  });

  test("design: the lockup keeps its width in the top bar of the API documentation at 390 px", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    test.skip(!designLogoUrl(), "logo replacement is switched off");
    await fresh(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await openDocs(page);
    const box = await page.locator(DOCS_LOGO).boundingBox();
    expect(
      box.width,
      `libretranslate docs: the lockup must keep ${DOCS_LOGO_WIDTH_AT_390} px at a 390 px viewport (tolerance ${DOCS_LOGO_TOLERANCE} px), it is ${box.width} px wide`,
    ).toBeGreaterThanOrEqual(DOCS_LOGO_WIDTH_AT_390 - DOCS_LOGO_TOLERANCE);
  });

  test("design: the API documentation loads without a blocked request", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    const own = [new URL(base()).origin, designLogoUrl() ? new URL(designLogoUrl()).origin : ""].filter(Boolean);
    const blocked = [];
    page.on("console", (message) => {
      if (/content security policy|refused to/i.test(message.text())) blocked.push(message.text().slice(0, 200));
    });
    page.on("requestfailed", (request) => {
      const reason = request.failure() ? request.failure().errorText : "";
      if (reason === "net::ERR_ABORTED") return;
      if (own.some((origin) => request.url().startsWith(origin))) {
        blocked.push(`${request.url()} ${reason}`);
      }
    });
    await fresh(page);
    await openDocs(page);
    await expandOperation(page, "post");
    expect(blocked, "libretranslate docs: no request may be blocked").toEqual([]);
  });

  test("design: a focused operation summary draws its ring in the focus token", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await openDocs(page);
    await expandOperation(page, "post");
    for (const mode of MODES) {
      await page.emulateMedia({ colorScheme: mode });
      const ring = await page.evaluate(() => {
        const active = document.activeElement;
        const probe = document.createElement("span");
        probe.style.color = "var(--design-focus, var(--design-link))";
        active.appendChild(probe);
        const expected = getComputedStyle(probe).color;
        probe.remove();
        const style = getComputedStyle(active);
        return {
          control: active.classList.contains("opblock-summary-control"),
          ring: `${style.outlineStyle} ${style.outlineColor}`,
          expected: `solid ${expected}`,
        };
      });
      const label = `libretranslate docs ${mode}`;
      expect(ring.control, `${label}: the click must leave the focus on the summary control`).toBe(true);
      expect(ring.ring, `${label}: the focus ring must be solid and use --design-focus`).toBe(ring.expected);
    }
    await page.emulateMedia({ colorScheme: null });
  });

  test("design: a chosen theme also reaches the API documentation", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await page.emulateMedia({ colorScheme: "light" });
    await openApp(page);
    await pickScheme(page, "dark");
    await openDocs(page);
    await expect(page.locator("html")).toHaveAttribute("data-design-theme", "dark");
    await assertToken(page, "body", "background-color", "--design-surface-1", "libretranslate docs forced dark");
    await page.evaluate(() => window.localStorage.removeItem("scheme"));
    await page.emulateMedia({ colorScheme: null });
  });
};
