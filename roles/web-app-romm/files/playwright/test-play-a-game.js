const { test, expect } = require("@playwright/test");

const { gotoOnion, inAppLogout, assertUnauthenticatedLanding } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const PLAYER = "#game";
const CANVAS = `${PLAYER} canvas`;
const CONTROL_BAR = `${PLAYER} .ejs_menu_bar`;
const MOVES = ["Enter", "ArrowLeft", "ArrowUp", "ArrowRight", "ArrowDown", "Enter", "ArrowLeft"];
const PHONE = { width: 390, height: 844 };

/**
 * Args:
 *   page: Playwright page to watch.
 *   home: domain whose hosts count as the platform's own.
 *
 * Returns:
 *   A live array of the requested addresses outside that domain.
 */
function watchForeignRequests(page, home) {
  const foreign = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (!/^(?:https?|wss?):$/.test(url.protocol)) return;
    if (url.hostname !== home && !url.hostname.endsWith(`.${home}`)) foreign.push(request.url());
  });
  return foreign;
}

/**
 * Args:
 *   page: signed-in Playwright page that ends with the game running and the control bar faded out.
 *   base: address of RomM.
 *   rom: library entry of the game.
 */
async function startGame(page, base, rom) {
  await gotoOnion(page, `${base}/rom/${rom.id}/ejs`);
  await page.locator(".r-ejs__play").click();
  await expect(page.locator(CANVAS)).toBeVisible({ timeout: resolveTimeout(60_000) });
  await page.waitForFunction(() => window.EJS_emulator && window.EJS_emulator.started, null, {
    timeout: resolveTimeout(60_000),
  });
  await expect(page.locator(CONTROL_BAR)).toHaveCSS("opacity", "0", { timeout: resolveTimeout(30_000) });
}

/**
 * Args:
 *   page: Playwright page with a running game; the pointer moves down as a hand does, which brings the control bar back.
 */
async function openControlBar(page) {
  const box = await page.locator(PLAYER).boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height - 5, { steps: 5 });
  await expect(page.locator(CONTROL_BAR)).toHaveCSS("opacity", "1", { timeout: resolveTimeout(10_000) });
}

/**
 * Args:
 *   cleanup: promise of the clean-up.
 *
 * Returns:
 *   A promise that settles with the clean-up and rejects after its deadline.
 */
function withDeadline(cleanup) {
  let timer;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("the clean-up exceeded its deadline")), resolveTimeout(60_000));
  });
  return Promise.race([cleanup, deadline]).finally(() => clearTimeout(timer));
}

exports.register = function (shared) {
  const { env, game } = shared;

  test("play: upload, scan, start, see a moving picture, save, resume and sign out", async ({ page, request }) => {
    test.skip(!env.uploads, "LIBRARY_UPLOADS_ENABLED=false: the library is read-only, so the test cannot bring its game");
    test.setTimeout(resolveTimeout(420_000)); // the scan of the library, then two starts of the emulator
    test.info().annotations.push({ type: "test game", description: `${game.title} by ${game.author}, ${game.licence} licence` });

    const bytes = await shared.downloadGame(request);
    await shared.signIn(page, shared.administrator);
    await shared.removeGame(page);
    const known = await shared.platformIds(page);
    try {
      const foreign = watchForeignRequests(page, env.canonicalDomain.split(".").slice(1).join("."));

      await gotoOnion(page, `${env.baseUrl}/upload`);
      await page.getByRole("combobox").first().click();
      await page.getByRole("option", { name: new RegExp(`^${game.platform}(?:\\s*\\d.*)?$`) }).click();
      await page.locator("input[type='file']").first().setInputFiles({
        name: game.fileName,
        mimeType: "application/octet-stream",
        buffer: bytes,
      });
      const stored = page.waitForResponse((response) => /\/api\/roms\/upload\/[^/]+\/complete$/.test(response.url()), {
        timeout: resolveTimeout(60_000),
      });
      await page.getByRole("button", { name: /^upload$/i }).click();
      expect((await stored).status(), "RomM must store the uploaded game").toBe(201);

      await gotoOnion(page, `${env.baseUrl}/scan`);
      await page.locator(".r-scan-card__start").click();
      await expect
        .poll(async () => (await shared.findGame(page)).length, {
          timeout: resolveTimeout(120_000),
          message: "the scan must add the game to the library",
        })
        .toBe(1);
      const [rom] = await shared.findGame(page);
      expect(rom.platform_slug, "the folder name must select the platform").toBe(game.platformSlug);

      const heartbeatAnswer = await request.get(`${env.baseUrl}/api/heartbeat`, { timeout: resolveTimeout(30_000) });
      const heartbeat = await heartbeatAnswer.json();
      expect(heartbeat.FILESYSTEM.FS_PLATFORMS, "a visitor must not learn which consoles the library holds").toEqual([]);

      const desktop = page.viewportSize();
      for (const viewport of [PHONE, desktop]) {
        await page.setViewportSize(viewport);
        await gotoOnion(page, `${env.baseUrl}/platform/${rom.platform_id}`);
        await page.locator(`a[href^='/rom/${rom.id}']`).first().click();
        await expect(page).toHaveURL(new RegExp(`/rom/${rom.id}(?:[/?#]|$)`), { timeout: resolveTimeout(30_000) });
      }

      await startGame(page, env.baseUrl, rom);
      const picture = async () => (await page.locator(CANVAS).screenshot()).toString("base64");
      const first = await picture();
      let turn = 0;
      await expect
        .poll(
          async () => {
            await page.keyboard.press(MOVES[turn++ % MOVES.length], { delay: 100 });
            return (await picture()) !== first;
          },
          { timeout: resolveTimeout(30_000), message: "the picture of the running game must move" },
        )
        .toBe(true);

      const saved = page.waitForResponse(
        (response) => new URL(response.url()).pathname === "/api/snapshots" && response.request().method() === "POST",
        { timeout: resolveTimeout(60_000) },
      );
      await openControlBar(page);
      await page.getByRole("button", { name: /save and quit/i }).click();
      expect((await saved).ok(), "RomM must store the save state").toBe(true);
      await expect(page).toHaveURL(new RegExp(`/rom/${rom.id}(?:[?#]|$)`), { timeout: resolveTimeout(30_000) });

      const states = await (await shared.api(page, "GET", `/states?rom_id=${rom.id}`)).json();
      expect(states.length, "the save state must be there for the next evening").toBeGreaterThan(0);

      const resumed = page.waitForResponse(
        (response) => new RegExp(`/api/(?:states|snapshots)/\\d+/content`).test(response.url()) && response.ok(),
        { timeout: resolveTimeout(120_000) },
      );
      await startGame(page, env.baseUrl, rom);
      await resumed;
      expect(foreign, "the browser must load nothing from a foreign host").toEqual([]);
    } finally {
      await withDeadline(shared.removeGame(page).then(() => shared.removeNewPlatforms(page, known))).catch((error) =>
        console.warn(`the test game or its platform stays in the library: ${error.message}`),
      );
    }

    await gotoOnion(page, `${env.baseUrl}/`);
    await inAppLogout(page);
    await assertUnauthenticatedLanding(page, env.baseUrl);
    const me = await shared.api(page, "GET", "/users/me");
    expect([401, 403], "the sign-out must end the session of RomM").toContain(me.status());
  });
};
