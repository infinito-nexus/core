const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { requireDotenvValue, runPeerExchangeFlow } = require("./personas");
const { env, expectLine, newPadName, signIn, withBiberInGroup, writeLine } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("biber ↔ administrator: two browsers write into one pad and see each other", async ({ browser }) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(420_000));
  const path = `/p/${newPadName("together")}`;
  await withBiberInGroup(browser, env.userGroup, () =>
    runPeerExchangeFlow(browser, {
      peerExchange: async ({ pageBiber, pageAdmin }) => {
        await signIn(pageAdmin, env.adminUsername, env.adminPassword, path);
        await writeLine(pageAdmin, "line of the administrator");
        await signIn(pageBiber, env.biberUsername, env.biberPassword, path);
        await expectLine(pageBiber, "line of the administrator", "biber MUST see the text of the administrator");
        await writeLine(pageBiber, "line of biber");
        await expectLine(pageAdmin, "line of biber", "The administrator MUST see the text of biber");

        const forged = { name: "forged.etherpad", mimeType: "application/json", buffer: Buffer.from("{}") };
        const answer = await pageBiber.request.post(`${env.baseUrl}${path}/import`, { multipart: { file: forged } });
        expect(await answer.json(), "A file that names its own authors MUST be refused").toMatchObject({
          message: "uploadFailed",
        });

        await pageAdmin.locator('[data-key="showusers"] button').click({ timeout: resolveTimeout(30_000) });
        await expect(
          pageAdmin.locator("#otheruserstable"),
          "The user list MUST show biber under the name from Keycloak",
        ).toContainText(requireDotenvValue(process.env.BIBER_FULL_NAME, "BIBER_FULL_NAME"), {
          timeout: resolveTimeout(30_000),
        });
      },
    }),
  );
});
