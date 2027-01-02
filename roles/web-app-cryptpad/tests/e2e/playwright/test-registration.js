const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { env, leavePlatform, visit } = require("./_shared");

test("administrator: the server refuses a new local account", async ({ page }) => {
  test.setTimeout(resolveTimeout(120_000)); // the Keycloak sign-in

  await visit(page, `${env.baseUrl}/register/`, env.administrator);
  await page.waitForFunction(() => window.require?.defined?.("jquery"), null, { timeout: resolveTimeout(60_000) });
  const answer = await page.evaluate(
    () =>
      new Promise((resolve) => {
        window.require(["/common/outer/login-block.js"], (Block) => {
          const blockKeys = Block.genkeys(window.crypto.getRandomValues(new Uint8Array(94)));
          Block.writeLoginBlock({ blockKeys, content: {} }, (error, answer) => resolve({ error, answer }));
        });
      })
  );
  expect(answer, "CryptPad closes the registration of local accounts").toMatchObject({
    error: "RESPONSE_REJECTED",
    answer: { errorCode: "E_RESTRICTED" },
  });

  await leavePlatform(page);
});
