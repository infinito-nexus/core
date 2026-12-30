const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");
const {
  assertCspResponseHeader,
  attachDiagnostics,
  expectHstsWhenTls,
  expectNoCspViolations,
  gotoOnion,
  installCspViolationObserver,
  ownResponseHeaders,
} = require("./personas");
const { env, newPadName, padText, signIn } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("oidc-login: the sign-in at Keycloak opens the start page and a pad within the content security policy", async ({
  page,
}) => {
  skipUnlessServiceEnabled("sso");
  test.setTimeout(resolveTimeout(240_000));
  await installCspViolationObserver(page);
  await signIn(page, env.adminUsername, env.adminPassword, "/");

  const diagnostics = attachDiagnostics(page);
  const start = await gotoOnion(page, `${env.baseUrl}/`);
  assertCspResponseHeader(start, "Etherpad start page");
  expectHstsWhenTls(await ownResponseHeaders(start), env.baseUrl, "Etherpad start page");
  await expect(page.locator("#padname"), "The start page MUST offer the field for a pad name").toBeVisible({
    timeout: resolveTimeout(30_000),
  });
  await expectNoCspViolations(page, diagnostics, "Etherpad start page");

  const pad = await gotoOnion(page, `${env.baseUrl}/p/${newPadName("login")}`);
  assertCspResponseHeader(pad, "Etherpad pad");
  await expect(padText(page), "The pad MUST load its editor").toBeVisible({ timeout: resolveTimeout(60_000) });
  await page.locator('[data-key="embed"] button').click({ timeout: resolveTimeout(30_000) });
  await page.locator("#linkinput").click({ timeout: resolveTimeout(30_000) });
  await expectNoCspViolations(page, diagnostics, "Etherpad pad");
});
