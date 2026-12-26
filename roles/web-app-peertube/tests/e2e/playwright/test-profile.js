const { test, expect } = require("@playwright/test");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { rootAccessToken, peertubeAccountOf } = require("./peertube-api");

exports.register = function (shared) {
  test("biber: OIDC account takes display name and email from the identity provider and stays the same account when its address differs", async ({ browser, page, request }) => {
    skipUnlessServiceEnabled("sso");
    expect(shared.env.biberFullName, "BIBER_FULL_NAME must be set").toBeTruthy();
    expect(shared.env.biberEmail, "BIBER_EMAIL must be set").toBeTruthy();

    await shared.signIn(page, shared.env.biberUsername, shared.env.biberPassword, "biber");
    await shared.logout(page);

    const accessToken = await rootAccessToken(
      request,
      shared.env.peertubeBaseUrl,
      shared.env.rootUsername,
      shared.env.rootPassword,
    );
    const account = await peertubeAccountOf(request, shared.env.peertubeBaseUrl, accessToken, shared.env.biberUsername);
    expect(
      account.account.displayName,
      "display-name-property MUST read the name claim, not the username",
    ).toBe(shared.env.biberFullName);
    expect(account.email.toLowerCase(), "mail-property MUST read the email claim").toBe(
      shared.env.biberEmail.toLowerCase(),
    );

    const writeEmail = (email) =>
      request.put(`${shared.env.peertubeBaseUrl}/api/v1/users/${account.id}`, {
        headers: { Authorization: `Bearer ${accessToken}` },
        data: { email },
        timeout: resolveTimeout(30_000),
      });
    const secondSession = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      const moved = await writeEmail(`moved.${shared.env.biberEmail}`);
      expect(moved.ok(), `root's change of biber's address answered ${moved.status()}`).toBe(true);

      await shared.signIn(await secondSession.newPage(), shared.env.biberUsername, shared.env.biberPassword, "biber");

      const reopened = await peertubeAccountOf(request, shared.env.peertubeBaseUrl, accessToken, shared.env.biberUsername);
      expect(
        reopened.email.toLowerCase(),
        "the OIDC login MUST find the account by its subject and correct the address there, not create a second account",
      ).toBe(shared.env.biberEmail.toLowerCase());
    } finally {
      await writeEmail(shared.env.biberEmail);
      await secondSession.close();
    }
  });
};
