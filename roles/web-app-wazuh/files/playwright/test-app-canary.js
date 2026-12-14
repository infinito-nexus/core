const { test, expect } = require("@playwright/test");
const { runAdminFlow, gotoOnion, apiFetchOnion, decodeDotenvQuotedValue, normalizeBaseUrl } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const shared = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

const canaryMarker = decodeDotenvQuotedValue(process.env.CANARY_MARKER);
const httpCanaryRuleId = decodeDotenvQuotedValue(process.env.HTTP_CANARY_RULE_ID);
const alertsIndex = decodeDotenvQuotedValue(process.env.ALERTS_INDEX);
const canaryWaitMs = Number(process.env.CANARY_WAIT_MS);
const canaryPollMs = Number(process.env.CANARY_POLL_MS);
const canaryApps = parseCanaryApps(process.env.CANARY_APPS);
const remoteAppSkip = decodeDotenvQuotedValue(process.env.REMOTE_APP_SKIP);
const transientProxyError =
  /Proxy connection timed out|Socks5 proxy rejected connection|Socket closed|socket hang up|ECONNRESET|ETIMEDOUT|ECONNREFUSED/i;

/**
 * @param {string | undefined} raw the dotenv value of CANARY_APPS.
 * @returns {Array<{entity: string, base_url: string, decoder: string, program: string, node: string}>}
 *   every opted-in app that declares services.wazuh.canary; node is the other node its task runs on, empty when local.
 */
function parseCanaryApps(raw) {
  if (raw === undefined) throw new Error("CANARY_APPS is not set");
  return JSON.parse(decodeDotenvQuotedValue(raw));
}

async function searchAlerts(page, marker) {
  let response;
  try {
    response = await apiFetchOnion(
      page.request,
      `${shared.env.appBaseUrl}/api/console/proxy?path=${encodeURIComponent(`${alertsIndex}/_search`)}&method=POST`,
      {
        method: "POST",
        headers: { "osd-xsrf": "true", "content-type": "application/json" },
        data: {
          size: 1,
          query: {
            bool: {
              filter: [
                { term: { "rule.id": httpCanaryRuleId } },
                { match_phrase: { full_log: marker } },
              ],
            },
          },
        },
      },
    );
  } catch (err) {
    if (!transientProxyError.test(String(err && err.message))) throw err;
    return null;
  }
  expect(response.status(), "dashboard console proxy answered").toBe(200);
  return (await response.json()).hits.hits;
}

async function ensureAlertsIndexPattern(page) {
  const headers = { "osd-xsrf": "true", "content-type": "application/json" };
  const found = await page.request.get(
    `${shared.env.appBaseUrl}/api/saved_objects/_find?type=index-pattern&fields=title&per_page=1000`,
    { headers },
  );
  expect(found.status(), "saved objects find answered").toBe(200);
  const existing = (await found.json()).saved_objects.find((o) => o.attributes.title === alertsIndex);
  if (existing) return existing.id;
  const created = await page.request.post(
    `${shared.env.appBaseUrl}/api/saved_objects/index-pattern/${encodeURIComponent(alertsIndex)}`,
    { headers, data: { attributes: { title: alertsIndex, timeFieldName: "timestamp" } } },
  );
  expect(created.status(), "index pattern created").toBe(200);
  return (await created.json()).id;
}

test("administrator: an app declares a Wazuh canary", () => {
  test.skip(canaryApps.length === 0, "no deployed app declares services.wazuh.canary, so there is no canary to check");
  expect(canaryApps.length).toBeGreaterThan(0);
});

for (const app of canaryApps) {
  test(`administrator: a ${app.entity} request shows up as its canary alert in the dashboard`, async ({ page }) => {
    skipUnlessServiceEnabled("sso");
    test.skip(app.node !== "", `${app.entity} runs on ${app.node}; ${remoteAppSkip}, skipping the canary`);
    const marker = `${app.entity}-pw-${Date.now()}`;

    await runAdminFlow(page, {
      adminInteraction: async (p) => {
        const probe = await p.context().newPage();
        await gotoOnion(probe, `${normalizeBaseUrl(app.base_url)}/${canaryMarker}-${marker}`, { waitUntil: "domcontentloaded" });
        await probe.close();

        let hits = [];
        await expect
          .poll(async () => (hits = (await searchAlerts(p, marker)) ?? hits).length, {
            timeout: resolveTimeout(canaryWaitMs),
            intervals: [canaryPollMs],
            message: `canary alert for ${marker} in ${alertsIndex}`,
          })
          .toBeGreaterThan(0);
        expect(hits[0]._source.decoder.name).toBe(app.decoder);
        expect(hits[0]._source.predecoder.program_name).toBe(app.program);

        const indexPatternId = await ensureAlertsIndexPattern(p);
        const kuery = `rule.id:${httpCanaryRuleId} and full_log:"${marker}"`;
        await gotoOnion(
          p,
          `${shared.env.appBaseUrl}/app/data-explorer/discover#?_a=(metadata:(indexPattern:'${encodeURIComponent(indexPatternId)}',view:discover))&_q=(query:(language:kuery,query:'${encodeURIComponent(kuery)}'))&_g=(time:(from:now-1h,to:now))`,
          { waitUntil: "domcontentloaded" },
        );
        await expect(p.locator("body")).toContainText(marker, { timeout: resolveTimeout(60_000) });
      },
    });
  });
}
