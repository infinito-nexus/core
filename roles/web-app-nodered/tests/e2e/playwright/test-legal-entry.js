const { test, expect } = require("@playwright/test");
const { generatedTopic } = require("./legal-check");
const { gotoOnion, readEnv } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { env, signIn } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("legal: the page of the runs leads a signed-in person to a generated legal page", async ({ page }) => {
  skipUnlessServiceEnabled("sso");
  const raw = readEnv("LEGAL_CHECK_JSON");
  test.skip(!raw, "the legal role is not deployed");
  const spec = JSON.parse(raw);
  test.skip(spec.entries.length === 0, "the legal role renders no page on this host");

  await signIn(page, env.adminUsername, env.adminPassword);
  const entry = page.locator(spec.selector).locator("a[data-infinito-legal]").first();
  await expect(entry).toBeVisible({ timeout: resolveTimeout(60_000) });
  await entry.click({ trial: true, timeout: resolveTimeout(10_000) });
  await gotoOnion(page, await entry.getAttribute("href"), { waitUntil: "domcontentloaded" });
  expect(generatedTopic(page.url(), spec.entries), "the entry must lead to a generated legal page").not.toBe("");
});
