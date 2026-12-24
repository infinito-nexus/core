const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const {
  callWithSession,
  env,
  signIn,
  vote,
  withBiberInUserGroup,
  withConversation,
  withFreshPage,
} = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

const VOTE_OUTSIDE_THE_GROUPS = {
  guest: { status: 200, dialogues: [] },
  verified: { status: 403, dialogues: [expect.stringContaining("may not use Polis")] },
};

test("biber: an account in neither group is refused", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(120_000)); // Keycloak round-trip plus the token exchange
  const started = [];
  page.on("request", (request) => {
    if (request.isNavigationRequest() && /openid-connect\/auth/.test(request.url())) started.push(request.url());
  });
  await signIn(page, env.biberUsername, env.biberPassword);
  await expect(page.getByText("Ask the administrators of the platform for access")).toBeVisible();
  const answer = await callWithSession(page, "POST", "/api/v3/conversations", { is_draft: true, is_active: true });
  expect(answer.status).toBe(403);
  expect(answer.text).toContain("polis_err_account_not_a_member");
  expect(started, "a refusal MUST NOT start the sign-in again").toHaveLength(1);
});

test("biber: an account in neither group votes only where a guest may", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000)); // two sign-ins and four page loads
  await withConversation(browser, new Set(), "Playwright neither group", async (_admin, conversation) => {
    await withFreshPage(browser, new Set(), async (page) => {
      const expected = VOTE_OUTSIDE_THE_GROUPS[env.participation];
      const dialogues = [];
      page.on("dialog", (dialogue) => {
        dialogues.push(dialogue.message());
        return dialogue.dismiss();
      });
      await signIn(page, env.biberUsername, env.biberPassword);
      expect(await vote(page, conversation, "agree")).toBe(expected.status);
      await expect.poll(() => dialogues, "a refusal MUST name its cause").toEqual(expected.dialogues);
    });
  });
});

test("biber: a member of the user group is refused the administrator action of creating a conversation", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(180_000)); // group change, Keycloak round-trip and the token exchange
  await withBiberInUserGroup(browser, () =>
    withFreshPage(browser, new Set(), async (page) => {
      await signIn(page, env.biberUsername, env.biberPassword);
      const listed = await callWithSession(page, "GET", "/api/v3/conversations", null);
      expect(listed.status, "a member MUST be served").toBe(200);
      const created = await callWithSession(page, "POST", "/api/v3/conversations", { is_draft: true, is_active: true });
      expect(created.status).toBe(403);
      expect(created.text).toContain("polis_err_administrators_only");
      const refused = page.waitForEvent("dialog", { timeout: resolveTimeout(60_000) });
      await page.getByRole("button", { name: "Create new conversation" }).click();
      const confirmed = page.getByRole("button", { name: "Create Conversation", exact: true }).click();
      const dialogue = await refused;
      const reason = dialogue.message();
      await dialogue.dismiss();
      await confirmed;
      expect(reason).toBe("Only an administrator can do this.");
      expect(page.url(), "a refusal MUST NOT lead to another page").toBe(`${env.appBaseUrl}/`);
    }),
  );
});
