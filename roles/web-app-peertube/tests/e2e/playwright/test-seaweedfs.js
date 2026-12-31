const path = require("path");
const { resolveTimeout, isOnionTarget } = require("./timeouts");
const { test, expect } = require("@playwright/test");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { gotoOnion, normalizeBaseUrl, requireDotenvValue, runSeaweedfsStorageCheck } = require("./personas");
const { signInViaOidc } = require("./peertube/login");

test.use({ ignoreHTTPSErrors: true });

const peertubeBaseUrl = normalizeBaseUrl(requireDotenvValue(process.env.PEERTUBE_BASE_URL, "PEERTUBE_BASE_URL"));
const adminUsername = requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME");
const adminPassword = requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD");

async function uploadWebVideo(page) {
  await gotoOnion(page, `${peertubeBaseUrl}/videos/upload`, { waitUntil: "domcontentloaded" });

  const marker = `infinito-storage-check-${Date.now()}`;

  const fileInput = page.locator("input[type='file']").first();
  await fileInput.waitFor({ state: "attached", timeout: resolveTimeout(60_000) });
  await fileInput.setInputFiles(path.join(__dirname, "fixtures", "video", "short.mp4"));

  const nameField = page
    .getByLabel(/name/i)
    .or(page.locator("input#name, input[formcontrolname='name'], input[name='name']"))
    .first();
  await nameField.waitFor({ state: "visible", timeout: resolveTimeout(60_000) });
  await nameField.fill(marker);

  const welcomeDialog = page.locator("ngb-modal-window, .modal.show, [role='dialog']").first();
  if (await welcomeDialog.isVisible().catch(() => false)) {
    const closeBtn = welcomeDialog
      .getByRole("button", { name: /close|got it|continue|skip|i'?m a/i })
      .or(welcomeDialog.locator("button.close, [aria-label='Close']"))
      .first();
    if (await closeBtn.isVisible().catch(() => false)) {
      await closeBtn.click().catch(() => {});
    } else {
      await page.keyboard.press("Escape").catch(() => {});
    }
    await welcomeDialog.waitFor({ state: "hidden", timeout: resolveTimeout(15_000) }).catch(() => {});
  }

  const publishButton = page.locator(".save-button > button").first();
  await publishButton.waitFor({ state: "visible", timeout: resolveTimeout(60_000) });
  await expect(
    publishButton,
    "expected the PeerTube publish button to become enabled after the upload finishes",
  ).toBeEnabled({ timeout: resolveTimeout(120_000) });

  await publishButton.click();

  const savedMarker = page
    .locator(".save-button > button[disabled]")
    .or(page.locator("my-video-watch, .video-info-name, h1.video-info-name"))
    .or(page.getByText(marker, { exact: false }))
    .first();
  await expect(
    savedMarker,
    `the uploaded video '${marker}' must be saved by PeerTube before the S3 move job runs`,
  ).toBeVisible({ timeout: resolveTimeout(120_000) });
}

test("seaweedfs: an uploaded PeerTube video is stored in the SeaweedFS bucket", async ({ page, browser }) => {
  test.skip(isOnionTarget(), "SeaweedFS filer UI is not a Tor surface on an onion node (headless backend)");
  skipUnlessServiceEnabled("seaweedfs");
  test.setTimeout(resolveTimeout(480_000));

  await runSeaweedfsStorageCheck(page, browser, {
    label: "a PeerTube video upload",
    pollDeadlineMs: 300_000,
    action: async (appPage) => {
      await signInViaOidc(appPage, adminUsername, adminPassword, "administrator");
      await uploadWebVideo(appPage);
    },
  });
});
