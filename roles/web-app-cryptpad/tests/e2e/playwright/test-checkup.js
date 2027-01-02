const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion, parseCspHeader } = require("./personas");
const { env, leavePlatform, visit } = require("./_shared");

/**
 * Stretches every timer of the page from 5 seconds on by the factor of the run.
 *
 * Args:
 *   page: the page, before it opens the check page.
 */
async function stretchLongTimers(page) {
  await page.addInitScript((factor) => {
    const start = window.setTimeout;
    window.setTimeout = (run, delay, ...rest) => start(run, delay >= 5_000 ? delay * factor : delay, ...rest);
  }, resolveTimeout(1));
}

test("administrator: CryptPad's own check page finds no error, and each address sends one policy", async ({ page }) => {
  test.setTimeout(resolveTimeout(180_000)); // the check page, which runs some fifty checks

  await stretchLongTimers(page);
  await visit(page, `${env.baseUrl}/checkup/`, env.administrator);
  await expect(page.locator(".report .summary"), "the check page finishes").toContainText(/[1-9]\d* \/ \d+ tests passed/, {
    timeout: resolveTimeout(90_000),
  });
  const errors = await page.locator(".cp-test-status.error:not(.warning, .info)").allInnerTexts();
  const expected = env.baseUrl.startsWith("https:") ? [] : [expect.stringContaining("HTTP Strict Transport Security")];
  expect(errors, "only an address without TLS goes without HSTS").toEqual(expected);

  for (const address of [env.baseUrl, env.sandboxUrl]) {
    const answer = await gotoOnion(page, `${address}/`);
    const policies = (await answer.headerValues("content-security-policy")).flatMap((value) => value.split("\n"));
    expect(policies, `${address} sends one policy`).toHaveLength(1);
    expect(parseCspHeader(policies[0])["script-src"], `${address} runs no script written into its page`).toEqual(
      expect.not.arrayContaining(["'unsafe-inline'"])
    );
  }

  await leavePlatform(page);
});
