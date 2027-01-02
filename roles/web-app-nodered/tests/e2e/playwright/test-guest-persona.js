const { test, expect } = require("@playwright/test");
const { apiGetOnion, runGuestFlow } = require("./personas");
const { resolveTimeout } = require("./timeouts");
const { env, EDITOR, FLOWS, RUNS } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

test("guest: start page -> sign-in -> no run, no flow, no editor", async ({ page }) => {
  await runGuestFlow(page);

  for (const path of [RUNS, FLOWS]) {
    const answer = await apiGetOnion(page.request, `${env.appBaseUrl}${path}`, {
      failOnStatusCode: false,
      maxRedirects: 0,
      timeout: resolveTimeout(30_000),
    });
    expect(answer.status(), `a guest must not read ${path}`).not.toBe(200);
  }

  const answer = await page.request.post(`${env.appBaseUrl}${EDITOR}flows`, {
    data: { flows: [] },
    failOnStatusCode: false,
    maxRedirects: 0,
    timeout: resolveTimeout(30_000),
  });
  expect(answer.status(), "a guest must not save flows").toBeGreaterThanOrEqual(300);
});

test("guest: a notice reaches the app past the sign-in", async ({ page }) => {
  const answer = await page.request.post(`${env.appBaseUrl}/hooks/none`, {
    data: {},
    failOnStatusCode: false,
    maxRedirects: 0,
    timeout: resolveTimeout(30_000),
  });
  expect(answer.status(), "the app must answer a notice for a sync it does not know").toBe(404);
});
