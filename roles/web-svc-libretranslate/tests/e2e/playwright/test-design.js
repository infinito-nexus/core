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
const { apiGetOnion, gotoOnion } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const {
  MODES,
  INPUT,
  OUTPUT,
  CARD_LINK,
  CODE,
  SWAGGER,
  TRADEMARK_TEXT,
  SHORT,
  GERMAN,
  LONG,
  DETECTION,
  DETECTED,
  MISSING_TEXT,
  LANGUAGES,
  EMPTY_FORM,
  ROLE_SHEET,
  COLOR_PROPERTY,
  base,
  designTitle,
  designLogoUrl,
  designFaviconUrl,
  fresh,
  visit,
  openApp,
  translate,
  showCard,
  openNavigation,
  storedScheme,
  pickScheme,
  hold,
  openDocs,
  expandOperation,
  tryOut,
  execute,
  appView,
  rawView,
  docsView,
} = require("./_shared");

exports.register = function () {
  test("design: corporate tokens apply in light and dark mode", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await openApp(page);
    await assertDesignTokens(page, "libretranslate");
    await openDocs(page);
    await assertDesignTokens(page, "libretranslate docs");
  });

  test("design: page, fields, frame, code and dividers take the tokens in both modes", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await openApp(page, EMPTY_FORM);
    await translate(page, SHORT);
    for (const mode of MODES) {
      await page.emulateMedia({ colorScheme: mode });
      const label = `libretranslate ${mode}`;
      await assertToken(page, "body", "background-color", "--design-surface-1", label);
      await assertToken(page, "h3.header", "color", "--design-text", label);
      await assertToken(page, INPUT, "background-color", "--design-surface-2", label);
      await assertToken(page, INPUT, "color", "--design-text", label);
      await assertToken(page, OUTPUT, "border-top-color", "--design-border-strong", label);
      await assertToken(page, CODE, "background-color", "--design-surface-2", label);
      await assertToken(page, CODE, "border-top-color", "--design-border", label);
      await assertToken(page, "nav", "background-color", "--design-frame", label);
      await assertToken(page, "footer.page-footer", "background-color", "--design-frame", label);
      await assertToken(page, "footer.page-footer h5", "color", "--design-on-frame", label);
      await assertToken(page, "footer.page-footer p a", "color", "--design-on-frame", label);
      await assertToken(page, ".btn-copy-translated", "color", "--design-text-muted", label);
    }
    await page.emulateMedia({ colorScheme: null });
  });

  test("design: the error card takes the tokens", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await visit(page, "/?lang=en");
    await showCard(page, TRADEMARK_TEXT);
    for (const mode of MODES) {
      await page.emulateMedia({ colorScheme: mode });
      const label = `libretranslate card ${mode}`;
      await assertToken(page, "#app .card .card-content", "background-color", "--design-surface-2", label);
      await assertToken(page, CARD_LINK, "color", "--design-link", label);
      await assertToken(page, "#app .card .card-action", "border-top-color", "--design-border", label);
    }
    await page.emulateMedia({ colorScheme: null });
    await assertReadable(page, ["#app .card .card-content p", CARD_LINK], "libretranslate card");
  });

  test("design: the translator stays readable in light and dark mode", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await openApp(page, EMPTY_FORM);
    await translate(page, SHORT);
    await assertLightAndDark(page, INPUT, "libretranslate translator");
    await assertReadable(
      page,
      [
        "h3.header",
        INPUT,
        OUTPUT,
        ".language-select select",
        ".btn-copy-translated",
        ".code-box p",
        `${CODE} code`,
        `${CODE} .token.string`,
        `${CODE} .token.punctuation`,
        { selector: `${CODE} .token.keyword`, optional: true },
        { selector: "#sourceLangLabel", optional: true },
        { selector: "#nav li a", optional: true },
        "footer.page-footer h5",
        "footer.page-footer .footer-copyright p",
      ],
      "libretranslate translator",
    );
  });

  test("design: every image the role stylesheet references is served", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await openApp(page);
    const sheet = await page.locator(ROLE_SHEET).first().getAttribute("href");
    const css = await (await apiGetOnion(page.request, sheet)).text();
    const targets = [...new Set([...css.matchAll(/url\(\s*["']?([^"')]+)["']?\s*\)/g)].map((match) => match[1]))]
      .filter((target) => !target.startsWith("data:"))
      .map((target) => new URL(target, sheet).href);
    test.skip(targets.length === 0, "the role stylesheet references no image besides data URIs");
    for (const target of targets) {
      const served = await apiGetOnion(page.request, target);
      expect(
        `${served.status()} ${served.headers()["content-type"]}`,
        `${target} must be served as an image; a relative url() resolves against the stylesheet on the CDN`,
      ).toMatch(/^200 image\//);
    }
  });

  test("design: no literal color in the role stylesheet, also inside its SVG images", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await openApp(page);
    const sheet = await page.locator(ROLE_SHEET).first().getAttribute("href");
    const css = await (await apiGetOnion(page.request, sheet)).text();
    const offenders = await page.evaluate(
      ([source, property]) => {
        const colorProperty = new RegExp(property);
        const keyword = (word) =>
          /^[a-z]+$/i.test(word) &&
          !/^(?:transparent|currentcolor|inherit|initial|unset|revert|none)$/i.test(word) &&
          CSS.supports("color", word);
        const literal = (value) =>
          /#[0-9a-f]{3,8}\b/i.test(value) ||
          /\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(\s*[\d.]/i.test(value) ||
          /var\(--[\w-]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*\)/.test(value) ||
          value.split(/[\s,()]+/).some(keyword);
        const unforced = source.replace(
          /@media\s*\(\s*forced-colors\s*:\s*active\s*\)\s*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/gi,
          "",
        );
        const hits = [];
        const images =
          /url\(\s*(?:"(data:image\/svg\+xml[^"]*)"|'(data:image\/svg\+xml[^']*)'|(data:image\/svg\+xml[^)]*))\s*\)/gi;
        for (const match of unforced.matchAll(images)) {
          const uri = match[1] || match[2] || match[3];
          const svg = uri.includes(";base64,")
            ? atob(uri.slice(uri.indexOf(";base64,") + 8))
            : decodeURIComponent(uri.slice(uri.indexOf(",") + 1));
          for (const [, attribute, value] of svg.matchAll(
            /\b(fill|stroke|stop-color|flood-color)\s*[=:]\s*["']?([^"';\s>)]+)/gi,
          )) {
            if (literal(value)) hits.push(`svg ${attribute}=${value}`);
          }
        }
        const declarations = unforced.replace(/url\((?:[^()"']|"[^"]*"|'[^']*')*\)/gi, "url()");
        for (const [, name, value] of declarations.matchAll(/(?:^|[{;])\s*(--[\w-]+|[a-z-]+)\s*:\s*([^;{}]+)/gm)) {
          if (colorProperty.test(name) && literal(value)) hits.push(`${name}: ${value.trim()}`);
        }
        return hits;
      },
      [css, COLOR_PROPERTY.source],
    );
    expect(
      offenders,
      "every color of the role stylesheet, also inside its SVG images, comes from a --design-* token",
    ).toEqual([]);
  });

  test("design: copy buttons and model toggles keep their image in the tone the role sets", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await openDocs(page);
    await page.route("**/languages", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(LANGUAGES) }),
    );
    await execute(page, "get");
    const models = page.locator(`${SWAGGER} section.models`);
    await models.scrollIntoViewIfNeeded({ timeout: resolveTimeout(10_000) });
    await models.locator("button.model-box-control").first().click({ timeout: resolveTimeout(10_000) });
    for (const mode of MODES) {
      await page.emulateMedia({ colorScheme: mode });
      const icons = await page.evaluate(() => {
        const read = (selector, pseudo) =>
          [...document.querySelectorAll(selector)].map((element) => {
            const style = getComputedStyle(element, pseudo);
            return { svg: style.backgroundImage.startsWith('url("data:image/svg+xml'), filter: style.filter };
          });
        return {
          invert: Number(getComputedStyle(document.documentElement).getPropertyValue("--design-invert")),
          copy: read(".swagger-ui .copy-to-clipboard button", null),
          toggle: read(".swagger-ui .model-toggle", "::after"),
        };
      });
      const label = `libretranslate docs ${mode}`;
      expect(icons.copy.length, `${label}: the response must show a copy button`).toBeGreaterThan(0);
      expect(icons.toggle.length, `${label}: the models must show a toggle`).toBeGreaterThan(0);
      for (const copy of icons.copy) {
        expect(copy, `${label}: a copy button must keep its image, drawn against --design-text-muted`).toEqual({
          svg: true,
          filter: `brightness(0) invert(${1 - icons.invert})`,
        });
      }
      for (const toggle of icons.toggle) {
        expect(toggle, `${label}: a model toggle must keep its image, drawn in the text tone`).toEqual({
          svg: true,
          filter: `brightness(0) invert(${icons.invert})`,
        });
      }
    }
    await page.emulateMedia({ colorScheme: null });
  });

  test("design: the theme switch drives the tokens", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await page.emulateMedia({ colorScheme: "light" });
    await openApp(page);
    const light = await tokenValue(page, "--design-surface-1", "color");
    await expect(page.locator("html")).not.toHaveAttribute("data-design-theme", /.+/);
    await pickScheme(page, "dark");
    await expect(page.locator("html")).toHaveAttribute("data-design-theme", "dark");
    await expect.poll(() => tokenValue(page, "--design-surface-1", "color")).not.toBe(light);
    await assertToken(page, "body", "background-color", "--design-surface-1", "libretranslate forced dark");
    await assertToken(page, INPUT, "color", "--design-text", "libretranslate forced dark");
    await pickScheme(page, "light");
    await expect.poll(() => storedScheme(page)).toBeNull();
    await expect(page.locator("html")).not.toHaveAttribute("data-design-theme", /.+/);
    await expect.poll(() => tokenValue(page, "--design-surface-1", "color")).toBe(light);
    await page.emulateMedia({ colorScheme: null });
  });

  test("design: every focus stop of the navigation bar draws its indicator in the frame text color", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    await fresh(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await openApp(page);
    const expected = await page.evaluate(() => {
      const probe = document.createElement("span");
      probe.style.color = "var(--design-on-frame)";
      document.querySelector("nav").appendChild(probe);
      const value = getComputedStyle(probe).color;
      probe.remove();
      return value;
    });
    const stops = await page.locator("#logo-container, #nav a:visible").count();
    expect(stops, "libretranslate: the navigation bar must hold focus stops").toBeGreaterThan(2);
    await page.locator("#logo-container").focus();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Shift+Tab");
    for (let index = 0; index < stops; index += 1) {
      const stop = await page.evaluate(() => {
        const active = document.activeElement;
        const style = getComputedStyle(active);
        return { inside: Boolean(active.closest("nav")), color: style.outlineColor, style: style.outlineStyle };
      });
      expect(stop.inside, `libretranslate: focus stop ${index} must sit inside the navigation bar`).toBe(true);
      expect(stop.style, `libretranslate: focus stop ${index} must draw an outline`).not.toBe("none");
      expect(stop.color, `libretranslate: focus stop ${index} must use --design-on-frame`).toBe(expected);
      await page.keyboard.press("Tab");
    }
  });

  test("design: logo, favicon and title are the configured ones", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    test.skip(!designLogoUrl() || !designTitle(), "logo or title replacement is switched off");
    await fresh(page);
    await openApp(page);
    await expect.poll(() => page.title()).toBe(designTitle());
    await expect(page.locator("h3.header")).toHaveText(designTitle());
    await expect
      .poll(() => page.evaluate(() => document.querySelector("link[rel~='icon']").href))
      .toBe(designFaviconUrl());
    const logo = page.locator("#logo-container img.logo");
    expect(await logo.evaluate((image) => getComputedStyle(image).content)).toContain(designLogoUrl());
    await expect(page.locator("#logo-container span")).toBeHidden();
    const box = await logo.boundingBox();
    expect(box.width, "libretranslate: the logo box must be wider than high").toBeGreaterThan(box.height * 1.5);
    const served = await (await apiGetOnion(page.request, designLogoUrl())).text();
    const onFrame = await page.evaluate(() => {
      const probe = document.createElement("canvas").getContext("2d");
      probe.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--design-on-frame").trim();
      return probe.fillStyle;
    });
    expect(served.toLowerCase(), "libretranslate: the lockup text must use the frame text color").toContain(
      `fill="${onFrame}"`,
    );
    await openDocs(page);
    await expect.poll(() => page.title()).toBe(designTitle());
    await expect
      .poll(() => page.evaluate(() => document.querySelector("link[rel~='icon']").href))
      .toBe(designFaviconUrl());
    const docsLogo = page.locator(`${SWAGGER} .topbar a.link img`);
    expect(await docsLogo.evaluate((image) => getComputedStyle(image).content)).toContain(designLogoUrl());
    const docsBox = await docsLogo.boundingBox();
    expect(docsBox.width, "libretranslate docs: the logo box must be wider than high").toBeGreaterThan(
      docsBox.height * 1.5,
    );
  });

  test("design: the app's theme switch raises no page error and leaves the injected sheets alone", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await fresh(page);
    await page.emulateMedia({ colorScheme: "light" });
    await openApp(page);
    const light = await tokenValue(page, "--design-surface-1", "color");
    await pickScheme(page, "dark");
    await pickScheme(page, "light");
    expect(
      errors,
      "the app walks every stylesheet at load and on a theme change; an injected one must not make it throw",
    ).toEqual([]);
    await page.emulateMedia({ colorScheme: "dark" });
    await expect
      .poll(() => tokenValue(page, "--design-surface-1", "color"), {
        message: "the app rewrote the color-scheme rule of the shared sheet: the tokens no longer follow the system",
      })
      .not.toBe(light);
    await page.emulateMedia({ colorScheme: null });
  });

  test("design: gallery of the translator and the API documentation", async ({ page }) => {
    skipUnlessServiceEnabled("design");
    test.skip(!galleryEnabled(), "INFINITO_PLAYWRIGHT_KEEP is not true");
    test.setTimeout(resolveTimeout(2_700_000));
    await fresh(page);
    await openApp(page);
    const hover = (selector) => (page) => page.locator(selector).first().hover({ timeout: resolveTimeout(10_000) });
    const scrollTo = (selector) => (page) =>
      page.locator(selector).first().scrollIntoViewIfNeeded({ timeout: resolveTimeout(10_000) });

    await captureDesignGallery(page, [
      appView("start", "/?lang=en"),
      rawView("trademark-card", "/?lang=en", (page) => showCard(page, TRADEMARK_TEXT)),
      rawView("card-dismiss-hover", "/?lang=en", async (page) => {
        await showCard(page, TRADEMARK_TEXT);
        await hover(CARD_LINK)(page);
      }),
      appView("translated", EMPTY_FORM, (page) => translate(page, SHORT)),
      appView("auto-detect", "/?lang=en&source=auto&target=en", (page) => translate(page, GERMAN, DETECTION)),
      appView("long-text", EMPTY_FORM, (page) =>
        translate(page, LONG, { alternatives: [], translatedText: LONG.replaceAll(SHORT, GERMAN) }),
      ),
      appView("code-boxes", EMPTY_FORM, async (page) => {
        await translate(page, SHORT);
        await scrollTo(".code-row-wrapper")(page);
      }),
      appView("input-focus", "/?lang=en", (page) => page.locator(INPUT).focus()),
      appView("source-select-focus", "/?lang=en", async (page) => {
        await page.locator(INPUT).focus();
        await page.keyboard.press("Shift+Tab");
        await page.keyboard.press("Shift+Tab");
        await page.keyboard.press("Shift+Tab");
      }),
      appView("delete-hover", EMPTY_FORM, async (page) => {
        await translate(page, SHORT);
        await hover(".btn-delete-text")(page);
      }),
      appView("copy-hover", EMPTY_FORM, async (page) => {
        await translate(page, SHORT);
        await hover(".btn-copy-translated")(page);
      }),
      appView("translating", EMPTY_FORM, async (page) => {
        await hold(page, "**/translate");
        await page.locator(INPUT).fill(SHORT);
        await page.locator(".progress.translate").waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
      }),
      rawView("loading", "/?lang=en", async (page) => {
        await hold(page, "**/frontend/settings");
        await gotoOnion(page, `${base()}/?lang=en`);
        await page.locator(".preloader-wrapper.active").waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
      }),
      appView("error-request-failed", EMPTY_FORM, async (page) => {
        await page.route("**/translate", (route) => route.abort());
        await page.locator(INPUT).fill(SHORT);
        await page.locator(CARD_LINK).waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
      }),
      appView("navigation", "/?lang=en", async (page) => {
        await openNavigation(page);
        await page.locator(".change-language a:visible").first().click({ timeout: resolveTimeout(10_000) });
        await page.locator("select#locales:visible").waitFor({ state: "visible", timeout: resolveTimeout(10_000) });
      }),
      appView("nav-link-hover", "/?lang=en", async (page) => {
        await openNavigation(page);
        await page.locator("a[href$='/docs']:visible").first().hover({ timeout: resolveTimeout(10_000) });
      }),
      appView("locale-german", "/?lang=de"),
      appView("theme-forced-dark", "/?lang=en", (page) => pickScheme(page, "dark")),
      appView("footer", "/?lang=en", scrollTo("footer.page-footer .footer-copyright")),
      docsView("docs"),
      docsView("docs-operation", async (page) => {
        await expandOperation(page, "post");
      }),
      docsView("docs-try-it-out", async (page) => {
        const block = await tryOut(page, "post");
        await block.locator(".btn.execute").scrollIntoViewIfNeeded({ timeout: resolveTimeout(10_000) });
      }),
      docsView("docs-response", async (page) => {
        const block = await execute(page, "get");
        await block.locator(".live-responses-table").scrollIntoViewIfNeeded({ timeout: resolveTimeout(10_000) });
      }),
      docsView("docs-post-response", async (page) => {
        await page.route("**/detect", (route) =>
          route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(DETECTED) }),
        );
        const block = await execute(page, "post");
        await block.locator(".live-responses-table").scrollIntoViewIfNeeded({ timeout: resolveTimeout(10_000) });
      }),
      docsView("docs-error-response", async (page) => {
        await page.route("**/detect", (route) =>
          route.fulfill({ status: 400, contentType: "application/json", body: JSON.stringify(MISSING_TEXT) }),
        );
        const block = await execute(page, "post");
        await block.locator(".live-responses-table").scrollIntoViewIfNeeded({ timeout: resolveTimeout(10_000) });
      }),
      docsView("docs-models", async (page) => {
        const models = page.locator(`${SWAGGER} section.models`);
        await models.scrollIntoViewIfNeeded({ timeout: resolveTimeout(10_000) });
        await models.locator("button.model-box-control").first().click({ timeout: resolveTimeout(10_000) });
        await models.locator(".model-box-control[aria-expanded='true']").first().waitFor({
          state: "visible",
          timeout: resolveTimeout(10_000),
        });
      }),
    ]);
  });
};
