const { test, expect } = require("@playwright/test");
const {
  assertCspResponseHeader,
  gotoOnion,
  installCspViolationObserver,
  normalizeBaseUrl,
  requireDotenvValue,
  runAdminFlow,
} = require("./personas");
const { resolveTimeout } = require("./timeouts");
const { EVAL_PROBE, expectOnlyKnownBlocks } = require("./_shared");

const baseUrl = normalizeBaseUrl(requireDotenvValue(process.env.APP_BASE_URL, "APP_BASE_URL"));
const monitorName = requireDotenvValue(process.env.MONITOR_NAME, "MONITOR_NAME");

test.use({ ignoreHTTPSErrors: true });

test("administrator: app -> monitor of a deployed app is up -> logout", async ({ page }) => {
  test.setTimeout(resolveTimeout(240_000)); // a fresh monitor that fails once is asked again only after 60 seconds
  await installCspViolationObserver(page);
  await runAdminFlow(page, {
    adminInteraction: async (app) => {
      assertCspResponseHeader(await gotoOnion(app, `${baseUrl}/dashboard`), "dashboard");
      const entry = app.getByTestId("monitor-list").getByRole("link", { name: monitorName });
      await expect(entry, "the deploy watches this app once").toHaveCount(1, { timeout: resolveTimeout(30_000) });
      await entry.click();
      await expect(app.getByRole("heading", { name: monitorName })).toBeVisible();
      await expect(app.getByText("Managed by the deploy: web-app-uptime-kuma")).toBeVisible();
      await expect(app.getByTestId("monitor-status"), "the watched app answers").toHaveText("Up", {
        timeout: resolveTimeout(130_000),
      });
      await expectOnlyKnownBlocks(app, [EVAL_PROBE]);
    },
  });
});
