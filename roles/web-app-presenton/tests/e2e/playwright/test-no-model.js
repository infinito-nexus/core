const { randomUUID } = require("node:crypto");
const { test, expect } = require("@playwright/test");
const { skipUnlessServiceDisabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { env, USERS, callApi, removeAccount, signIn } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("administrator: without a model the app says what is missing", async ({ browser, page }) => {
  skipUnlessServiceDisabled("sso");
  skipUnlessServiceDisabled("litellm");
  skipUnlessServiceDisabled("mock");
  test.setTimeout(resolveTimeout(120_000)); // slowest step: two sign-ins, each with a full page load

  await signIn(page, env.adminUsername, env.adminPassword);
  await expect(page.getByText("Text Generation Settings"), "the administrator must be led to the model settings").toBeVisible({
    timeout: resolveTimeout(30_000),
  });

  const member = { username: `member-${randomUUID().slice(0, 8)}`, password: randomUUID() };
  const created = await callApi(page, "POST", USERS, member);
  expect(created.status, "the administrator must be able to add an account").toBe(201);
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const memberPage = await context.newPage();
    await signIn(memberPage, member.username, member.password);
    await expect(
      memberPage.getByText("Ask the administrator to configure the AI providers in Settings.").first(),
      "an ordinary person must read who can help",
    ).toBeVisible({ timeout: resolveTimeout(30_000) });
  } finally {
    await context.close();
    await removeAccount(page, created.json.id);
  }
});
