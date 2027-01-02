const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { gotoOnion, performKeycloakLoginForm } = require("./personas");
const { env, vote, withBiberInUserGroup, withConversation, withFreshPage } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

const GUEST_VOTE = {
  guest: { status: 200, votes: 1 },
  verified: { status: 401, votes: 0 },
};

function parentDomain(hostname) {
  return hostname.split(".").slice(1).join(".");
}

/**
 * Args:
 *   page: a page of a fresh context.
 *   conversation: the id of the conversation.
 *   choice: the vote button to click.
 *   account: `{ username, password }` of the person.
 */
async function takePart(page, conversation, choice, account) {
  const dialogues = [];
  page.on("dialog", (dialogue) => {
    dialogues.push(dialogue.message());
    return dialogue.dismiss();
  });
  const first = await vote(page, conversation, choice);
  expect(first, "the answer to the first click").toBe(GUEST_VOTE[env.participation].status);
  if (env.participation === "verified") {
    await page.waitForURL(/openid-connect\/auth/, { timeout: resolveTimeout(60_000) });
    await performKeycloakLoginForm(page, account.username, account.password);
    await page.waitForURL(`${env.appBaseUrl}/${conversation}`, { timeout: resolveTimeout(60_000) });
    expect(await vote(page, conversation, choice), "a signed-in vote MUST be stored").toBe(200);
  }
  await gotoOnion(page, `${env.appBaseUrl}/${conversation}`, { waitUntil: "domcontentloaded" });
  await expect(page.getByText(/voted on all the statements/i), "a returning person MUST be recognised").toBeVisible({
    timeout: resolveTimeout(60_000),
  });
  expect(dialogues, "voting MUST NOT open an error dialogue").toEqual([]);
}

/**
 * Args:
 *   page: the administrator's signed-in page.
 *   conversation: the id of the conversation.
 *   votes: the number of votes the page has to show.
 */
async function expectVotesOnMonitor(page, conversation, votes) {
  await gotoOnion(page, `${env.appBaseUrl}/m/${conversation}/stats`, { waitUntil: "domcontentloaded" });
  await expect(page.locator("body")).toContainText(new RegExp(`${votes}\\s*participants? voted\\s*${votes}\\s*votes? (was|were) cast`), {
    timeout: resolveTimeout(60_000),
  });
}

test("conversation: an administrator asks, two people vote, the report shows both votes", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(300_000)); // three sign-ins, a group change and the wait for the statistics worker
  const hosts = new Set();
  await withConversation(browser, hosts, "Playwright two votes", async (admin, conversation) => {
    await withBiberInUserGroup(browser, async () => {
      await withFreshPage(browser, hosts, (page) =>
        takePart(page, conversation, "agree", { username: env.adminUsername, password: env.adminPassword }),
      );
      await withFreshPage(browser, hosts, (page) =>
        takePart(page, conversation, "disagree", { username: env.biberUsername, password: env.biberPassword }),
      );
    });
    await expectVotesOnMonitor(admin, conversation, 2);

    await gotoOnion(admin, `${env.appBaseUrl}/m/${conversation}/reports`, { waitUntil: "domcontentloaded" });
    await admin.getByRole("button", { name: "Create report url" }).click();
    const entry = admin.getByText(/Report ID: r[0-9A-Za-z]+/);
    await expect(entry).toBeVisible({ timeout: resolveTimeout(30_000) });
    const report = (await entry.innerText()).match(/Report ID: (r[0-9A-Za-z]+)/)[1];
    await expect(async () => {
      await gotoOnion(admin, `${env.appBaseUrl}/report/${report}`, { waitUntil: "domcontentloaded" });
      await expect(admin.locator("body")).toContainText(/50%\s*50%\s*0%\s*\(2\)/, { timeout: resolveTimeout(15_000) });
    }, "the report MUST show one agreement and one refusal").toPass({ timeout: resolveTimeout(90_000) });
  });

  const own = [parentDomain(env.canonicalDomain), parentDomain(new URL(env.appBaseUrl).hostname)];
  const issuer = new URL(env.keycloakBaseUrl).hostname;
  const foreign = [...hosts].filter(
    (host) => host !== issuer && !own.some((domain) => host === domain || host.endsWith(`.${domain}`)),
  );
  expect(foreign, "the browser MUST NOT ask a host outside the installation").toEqual([]);
});

/**
 * Args:
 *   page: a page that shows the conversation.
 *   text: the statement, or null to submit what the box holds already.
 *
 * Returns:
 *   The HTTP status the server answers the statement with.
 */
async function submitStatement(page, text) {
  if (text !== null) await page.locator("#comment_form_textarea").fill(text, { timeout: resolveTimeout(60_000) });
  const answer = page.waitForResponse(
    (response) => response.url().endsWith("/api/v3/comments") && response.request().method() === "POST",
    { timeout: resolveTimeout(60_000) },
  );
  await page.locator("#comment_button").click();
  return (await answer).status();
}

test("participation: a statement is stored, or waits in the box until the sign-in is done", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(240_000)); // two sign-ins, a group change and five page loads
  const statement = "The town needs a public library";
  await withConversation(browser, new Set(), "Playwright statement", async (_admin, conversation) => {
    await withBiberInUserGroup(browser, () =>
      withFreshPage(browser, new Set(), async (page) => {
        await gotoOnion(page, `${env.appBaseUrl}/${conversation}`, { waitUntil: "domcontentloaded" });
        expect(await submitStatement(page, statement)).toBe(GUEST_VOTE[env.participation].status);
        if (env.participation === "verified") {
          await page.waitForURL(/openid-connect\/auth/, { timeout: resolveTimeout(60_000) });
          await performKeycloakLoginForm(page, env.biberUsername, env.biberPassword);
          await expect(page.locator("#comment_form_textarea")).toHaveValue(statement, {
            timeout: resolveTimeout(60_000),
          });
          expect(await submitStatement(page, null)).toBe(200);
        }
        await expect(page.locator("#comment_sent_message")).toBeVisible();
        await expect(page.locator("#comment_form_textarea")).toHaveValue("");
      }),
    );
  });
});

test("voting page: the help icon answers the keyboard under the content security policy", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000)); // one sign-in and four page loads
  await withConversation(browser, new Set(), "Playwright help icon", async (_admin, conversation) => {
    await withFreshPage(browser, new Set(), async (guest) => {
      await gotoOnion(guest, `${env.appBaseUrl}/${conversation}`, { waitUntil: "domcontentloaded" });
      const opened = guest.waitForEvent("dialog", { timeout: resolveTimeout(60_000) });
      const pressed = guest.locator("#importantHelp").press("Enter", { timeout: resolveTimeout(60_000) });
      const dialogue = await opened;
      const explanation = dialogue.message();
      await dialogue.dismiss();
      await pressed;
      expect(explanation).toMatch(/important/i);
    });
  });
});

test("participation: a direct vote without a sign-in follows the setting", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000)); // one sign-in and five page loads
  const expected = GUEST_VOTE[env.participation];
  await withConversation(browser, new Set(), "Playwright direct vote", async (admin, conversation) => {
    const status = await withFreshPage(browser, new Set(), async (guest) => {
      const response = await guest.request.post(`${env.appBaseUrl}/api/v3/votes`, {
        data: { conversation_id: conversation, tid: 0, vote: -1, pid: -1, agid: 1, lang: "en" },
      });
      return response.status();
    });
    expect(status).toBe(expected.status);
    await expectVotesOnMonitor(admin, conversation, expected.votes);
  });
});
