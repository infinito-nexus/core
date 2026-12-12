const { test, expect } = require("@playwright/test");

const { openAdminSignInForm } = require("./admin");
const { decodeDotenvQuotedValue, normalizeBaseUrl, waitForEmailInMailbox, webmailSsoLogin } = require("./personas");
const { isServiceEnabled, skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");

const RESET_SUBJECT = "Password Reset Confirmation";
const RESET_ACCEPTED_OR_THROTTLED = /email you a link|too many requests/i;

test("email: an admin password-reset request reaches the administrator's mailbox", async ({ page }) => {
  skipUnlessServiceEnabled("email");
  test.skip(!isServiceEnabled("sso"), "the webmail sign-in that reads the mailbox runs through Keycloak");
  const webmailBaseUrl = normalizeBaseUrl(decodeDotenvQuotedValue(process.env.WEBMAIL_BASE_URL || ""));
  test.skip(!webmailBaseUrl, "the active mail provider serves no webmail vhost to read from");
  test.setTimeout(resolveTimeout(300_000));

  const adminEmail = decodeDotenvQuotedValue(process.env.ADMIN_EMAIL || "");
  const adminUsername = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME || "");
  const adminPassword = decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD || "");
  expect(adminEmail, "ADMIN_EMAIL must be set").toBeTruthy();
  expect(adminUsername, "ADMIN_USERNAME must be set").toBeTruthy();
  expect(adminPassword, "ADMIN_PASSWORD must be set").toBeTruthy();

  await openAdminSignInForm(page);
  await page.locator(".action-forgotpassword").click({ timeout: resolveTimeout(30_000) });
  await page.locator("#email").fill(adminEmail);
  await page.locator(".action-retrieve").click();
  await expect(
    page.locator(".messages"),
    "Magento must accept the reset request, or throttle a retry of an accepted one, instead of reporting that it could not send the email",
  ).toContainText(RESET_ACCEPTED_OR_THROTTLED, { timeout: resolveTimeout(60_000) });

  const mailbox = await page.context().newPage();
  try {
    await webmailSsoLogin(mailbox, adminUsername, adminPassword, webmailBaseUrl);
    const row = await waitForEmailInMailbox(mailbox, webmailBaseUrl, RESET_SUBJECT, resolveTimeout(120_000));
    await expect(row, "the reset mail Magento relayed through the mail provider must reach the administrator's mailbox").toBeVisible();
  } finally {
    await mailbox.close().catch(() => {});
  }
});
