/**
 * Read a message back out of the recipient's mailbox, through the mail
 * provider's webmail.
 *
 * Outbound mail configuration fails in ways the sender never notices: an
 * implicit-TLS port announced as STARTTLS, AUTH offered on a listener that has
 * none, or a relay the application can reach but the provider rejects. In every
 * one of those the send call still returns success. The only proof that a
 * setting is right is the message arriving, so these helpers exist for any role
 * whose configuration decides how mail leaves it.
 *
 *   `webmailSsoLogin(page, username, password, baseUrl)`
 *     Drives the provider's webmail login. The webmail redirects to Keycloak on
 *     its own (`oauth_login_redirect`), so this only has to click an SSO control
 *     when one is rendered, then fill the Keycloak form. A caller that already
 *     holds a Keycloak session never sees a form — the redirect answers straight
 *     back into the mailbox — so the helper waits for whichever of the two
 *     surfaces arrives instead of hanging on the form.
 *
 *   `roundcubeSettled(page, mailbox = null)`
 *     Resolves once Roundcube's init ran and none of its requests is in flight.
 *     With a `mailbox` it also waits until that folder is the open one, so a
 *     failed folder switch never reads the previous folder's list.
 *
 *   `mailboxBaseline(page, baseUrl, subject, testInfo)`
 *     Counts the messages whose subject matches, per polled folder, before the
 *     caller triggers a new one. A mailbox that outlives a run still holds the
 *     message an earlier run triggered, and that one must not prove this run.
 *     The first attempt stores the counts under the project's output directory
 *     and every retry reads them back, so a message an earlier attempt of the
 *     same run triggered still counts when the retry is throttled.
 *
 *   `waitForEmailInMailbox(page, baseUrl, subject, timeout, baseline = {})`
 *     Polls INBOX and Junk for a message whose subject matches, and returns its
 *     row. With a `baseline` from `mailboxBaseline` it waits for a folder to hold
 *     more matching messages than the baseline counted there. A folder whose
 *     switch failed is skipped for that round instead of read. Junk is not a
 *     fallback for a broken setup: a test domain publishes no mail-auth DNS, so a
 *     correctly delivered message is legitimately filed there. Folders are
 *     switched by `_mbox` URL, because clicking a folder link hangs when the row
 *     it points at is not actionable yet.
 */

const fs = require("node:fs");
const path = require("node:path");

const { performKeycloakLoginForm } = require("./keycloak");
const { gotoOnion } = require("./onion");
const { resolveTimeout } = require("../../timeouts");

const MAIL_UI = "#messagelist, .compose, a[href*='_action=compose'], .toolbar";
const MESSAGE_LIST = "#messagelist, table.messagelist";
const SSO_CONTROL = /sso|single sign.?on|login with|openid/i;

const MAILBOXES = ["INBOX", "Junk Mail"];

async function webmailSsoLogin(page, username, password, baseUrl) {
  await gotoOnion(page, `${baseUrl}/`);
  const ssoButton = page
    .getByRole("button", { name: SSO_CONTROL })
    .or(page.getByRole("link", { name: SSO_CONTROL }));
  if (await ssoButton.first().isVisible().catch(() => false)) {
    await ssoButton.first().click({ timeout: resolveTimeout(30_000) });
  }

  const mailUi = page.locator(MAIL_UI).first();
  const usernameField = page
    .getByRole("textbox", { name: /username|email/i })
    .or(page.locator("input[name='username'], input#username"))
    .first();

  await Promise.any([
    mailUi.waitFor({ state: "visible", timeout: resolveTimeout(60_000) }),
    usernameField.waitFor({ state: "visible", timeout: resolveTimeout(60_000) }),
  ]);
  if (await usernameField.isVisible().catch(() => false)) {
    await performKeycloakLoginForm(page, username, password);
  }
  await mailUi.waitFor({ state: "visible", timeout: resolveTimeout(60_000) });
}

function messageRows(page, subject) {
  return page.locator(MESSAGE_LIST).locator("tbody tr").filter({ hasText: subject });
}

function messageRow(page, subject) {
  return messageRows(page, subject).first();
}

async function openMailbox(page, baseUrl, mailbox) {
  await gotoOnion(page, `${baseUrl}/?_task=mail&_mbox=${encodeURIComponent(mailbox)}`, {
    waitUntil: "domcontentloaded",
  }).catch(() => {});
  await page.waitForTimeout(resolveTimeout(2_000));
}

async function roundcubeSettled(page, mailbox = null) {
  await page.waitForFunction(
    (mbox) =>
      Boolean(
        window.rcmail &&
          window.rcmail.loaded &&
          (mbox === null || window.rcmail.env.mailbox === mbox) &&
          window.jQuery &&
          window.jQuery.active === 0,
      ),
    mailbox,
    { timeout: resolveTimeout(30_000) },
  );
}

async function isOpenMailbox(page, mailbox) {
  return page
    .evaluate((mbox) => Boolean(window.rcmail && window.rcmail.env && window.rcmail.env.mailbox === mbox), mailbox)
    .catch(() => false);
}

async function mailboxBaseline(page, baseUrl, subject, testInfo) {
  const stored = path.join(testInfo.project.outputDir, `mailbox-baseline-${testInfo.testId}.json`);
  if (testInfo.retry > 0 && fs.existsSync(stored)) {
    return JSON.parse(fs.readFileSync(stored, "utf8"));
  }
  const baseline = {};
  for (const mailbox of MAILBOXES) {
    await openMailbox(page, baseUrl, mailbox);
    await page.locator(MESSAGE_LIST).first().waitFor({ state: "attached", timeout: resolveTimeout(30_000) });
    await roundcubeSettled(page, mailbox);
    baseline[mailbox] = await messageRows(page, subject).count();
  }
  fs.mkdirSync(path.dirname(stored), { recursive: true });
  fs.writeFileSync(stored, JSON.stringify(baseline));
  return baseline;
}

async function waitForEmailInMailbox(page, baseUrl, subject, timeout = resolveTimeout(90_000), baseline = {}) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    for (const mailbox of MAILBOXES) {
      await openMailbox(page, baseUrl, mailbox);
      if (
        (await isOpenMailbox(page, mailbox)) &&
        (await messageRow(page, subject).isVisible().catch(() => false)) &&
        (baseline[mailbox] === undefined ||
          (await messageRows(page, subject).count().catch(() => 0)) > baseline[mailbox])
      ) {
        return messageRow(page, subject);
      }
    }
  }
  throw new Error(
    `Timed out waiting for a message matching "${subject}" in ${MAILBOXES.join(" / ")}`
  );
}

module.exports = { mailboxBaseline, roundcubeSettled, webmailSsoLogin, waitForEmailInMailbox };
