const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, performKeycloakLoginForm } = require("./personas");
const workspaces = require("./workspace-fixture");

const LABEL = "administrator-monitoring";
const MONITORING_TEMPLATE = "monitoring";
const SSH_PORT = 22;
const HTTPS_PORT = 443;
const AGENT_AND_TRAFFIC_OFF = { platform_monitoring: { agent: false, traffic: false } };
const TRAFFIC_SERIES = "nginx_http_";
const HEALTH_SERIES = "nginx_stack_up";

const SETUP_MS = 125 * 60_000;
const CLEANUP_MS = 65 * 60_000;
const DEPLOY_MS = 70 * 60_000;
const RUN_MS = 15 * 60_000;
const SCRAPE_MS = 5 * 60_000;
const REQUEST_MS = 30_000;
const POLL_MS = 15_000;

const checkmkBaseUrl = normalizeBaseUrl(process.env.CHECKMK_BASE_URL || "");
const checkmkSite = decodeDotenvQuotedValue(process.env.CHECKMK_SITE || "");
const prometheusBaseUrl = normalizeBaseUrl(process.env.PROMETHEUS_BASE_URL || "");
const adminUsername = decodeDotenvQuotedValue(process.env.ADMIN_USERNAME);
const adminPassword = decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD);
const biberUsername = decodeDotenvQuotedValue(process.env.BIBER_USERNAME);
const biberPassword = decodeDotenvQuotedValue(process.env.BIBER_PASSWORD);

/**
 * Args:
 *   run: a finished `monitoring` task.
 *   workspace: the bare workspace id it ran for.
 *
 * Returns:
 *   `checkmk` and `prometheus` of its last output line, which names exactly
 *   the workspace and MONITOR_HOST.
 */
function monitoringResult(run, workspace, host) {
  workspaces.expectSucceeded(run, `${LABEL}: the monitoring run`);
  const result = JSON.parse(workspaces.lastLine(run.lines));
  expect(Object.keys(result).sort(), `${LABEL}: the last line holds exactly workspace, host, checkmk and prometheus`).toEqual([
    "checkmk",
    "host",
    "prometheus",
    "workspace",
  ]);
  expect(result.workspace, `${LABEL}: the last line names its workspace`).toBe(workspace);
  expect(result.host, `${LABEL}: the last line names MONITOR_HOST`).toBe(host);
  return { checkmk: result.checkmk, prometheus: result.prometheus };
}

/**
 * Args:
 *   target: `sharedTarget` of the workspace fixture.
 *
 * Returns:
 *   The host variables the template reads without a fallback: the address
 *   and the pinned host key. The Prometheus domain comes from the deploy's
 *   DNS label, which the template derives it from as well.
 */
function monitoredVars(target) {
  return { ansible_host: target.address, ssh_host_key: target.hostKey };
}

/**
 * Args:
 *   action: `apply` or `remove`.
 *   workspace: the bare workspace id.
 *   instance: the result of `deployToSharedTarget`.
 *
 * Returns:
 *   The survey of one `monitoring` run: `apply` names the pinned commit and
 *   the DNS label of the deploy, `remove` takes neither.
 */
function monitoringSurvey(action, workspace, instance) {
  const survey = { WORKSPACE: workspace, MONITOR_ACTION: action, MONITOR_HOST: instance.target.address };
  if (action === "remove") {
    return survey;
  }
  return { ...survey, INVENTORY_COMMIT: instance.commit, DNS_LABEL: workspaces.DEPLOY_ORDER.DNS_LABEL };
}

/**
 * Args:
 *   page: a page of the browser context the sign-in lands in.
 *   url: an SSO-gated page.
 *   username, password: the account that signs in.
 */
async function signIn(page, url, username, password) {
  await gotoOnion(page, url, { timeout: resolveTimeout(REQUEST_MS) });
  if (/\/realms\//.test(page.url())) {
    await performKeycloakLoginForm(page, username, password);
  }
}

/**
 * Args:
 *   page: a page signed in to the platform's Prometheus.
 *   query: a PromQL instant query.
 *
 * Returns:
 *   The result vector.
 */
async function promql(page, query) {
  const response = await page.request.get(`${prometheusBaseUrl}/api/v1/query?query=${encodeURIComponent(query)}`, {
    timeout: resolveTimeout(REQUEST_MS),
  });
  expect(response.status(), `${LABEL}: Prometheus must answer ${query}`).toBe(200);
  return (await response.json()).data.result;
}

/**
 * Args:
 *   workspace: `ws-<id>`.
 *   host: the inventory host.
 *   kind: what the series names start with.
 *
 * Returns:
 *   The query that counts the instance's series of that kind.
 */
function seriesQuery(workspace, host, kind) {
  return `count by (instance) ({workspace="${workspace}", instance="${host}", __name__=~"${kind}.*"})`;
}

/**
 * Args:
 *   page: a page signed in as an account without the administrator role.
 *   url: an address only an administrator may read.
 *   workspace: `ws-<id>`, which the answer must not name.
 */
async function expectRefused(page, url, workspace) {
  const response = await page.request.get(url, { headers: { Accept: "application/json" }, timeout: resolveTimeout(REQUEST_MS) });
  expect([401, 403], `${LABEL}: ${url} must refuse a non-administrator, got ${response.status()}`).toContain(response.status());
  expect(await response.text(), `${LABEL}: the refusal of ${url} must not name ${workspace}`).not.toContain(workspace);
}

exports.register = function (shared) {
  test.describe("workspace monitoring template", () => {
    test.describe.configure({ retries: 0, mode: "serial" });
    let own;
    let workspace;
    let platform;
    let template;
    let instance;
    let monitored;

    async function monitor(action, label) {
      const run = await workspaces.runTemplate(
        shared,
        own.page,
        platform.id,
        template.id,
        monitoringSurvey(action, own.workspace, instance),
        RUN_MS,
        `${LABEL}: ${label}`,
      );
      return monitoringResult(run, own.workspace, instance.target.address);
    }

    async function checkmkHosts(page) {
      const response = await page.request.get(
        `${checkmkBaseUrl}/${checkmkSite}/check_mk/api/1.0/objects/folder_config/~workspaces~${workspace}/collections/hosts`,
        { headers: { Accept: "application/json" }, timeout: resolveTimeout(REQUEST_MS) },
      );
      if (response.status() === 404) {
        return [];
      }
      expect(response.status(), `${LABEL}: Checkmk must list the workspace folder`).toBe(200);
      return (await response.json()).value;
    }

    async function seriesOf(page, kind) {
      return promql(page, seriesQuery(workspace, instance.target.address, kind));
    }

    test.beforeAll(async ({ browser }) => {
      test.skip(!checkmkBaseUrl || !checkmkSite || !prometheusBaseUrl, "the Semaphore variant deploys no web-app-checkmk or web-app-prometheus");
      workspaces.skipUnlessWorkspaces();
      test.setTimeout(resolveTimeout(SETUP_MS));
      own = workspaces.workspaceFixture();
      const address = await workspaces.sharedTargetAddress();
      await workspaces.openWorkspace(shared, browser, own, `${address}:${SSH_PORT},${address}:${HTTPS_PORT}`, LABEL);
      workspace = `ws-${own.workspace}`;
      platform = await workspaces.namedProject(shared, own.page, decodeDotenvQuotedValue(process.env.SEMAPHORE_WORKSPACES_PROJECT_NAME));
      template = await workspaces.namedTemplate(shared, own.page, platform.id, MONITORING_TEMPLATE);
      monitored = monitoredVars(await workspaces.sharedTarget(shared, own.page));
      instance = await workspaces.deployToSharedTarget(shared, own, { roles: ["web-app-prometheus"], hostVars: monitored }, LABEL);
    });

    test.afterAll(async () => {
      test.setTimeout(resolveTimeout(CLEANUP_MS));
      if (own && own.context) {
        if (template && instance) {
          await monitor("remove", "cleanup remove");
        }
        await workspaces.closeWorkspace(shared, own, LABEL);
      }
    });

    test("monitoring: the template takes WORKSPACE, MONITOR_ACTION, MONITOR_HOST, INVENTORY_COMMIT and DNS_LABEL only and refuses anything else", async () => {
      test.setTimeout(resolveTimeout(7 * RUN_MS));
      expect(workspaces.surveyOf(template).map((variable) => variable.name).sort()).toEqual([
        "DNS_LABEL",
        "INVENTORY_COMMIT",
        "MONITOR_ACTION",
        "MONITOR_HOST",
        "WORKSPACE",
      ]);
      workspaces.expectLockedTemplate(template, LABEL);
      const valid = monitoringSurvey("apply", own.workspace, instance);
      for (const survey of [
        { ...valid, WORKSPACE: workspace },
        { ...valid, MONITOR_ACTION: "destroy" },
        { ...valid, MONITOR_HOST: "bad host" },
        { ...valid, DNS_LABEL: "Bad_Label" },
        { ...monitoringSurvey("remove", own.workspace, instance), INVENTORY_COMMIT: valid.INVENTORY_COMMIT },
        { ...monitoringSurvey("remove", own.workspace, instance), DNS_LABEL: valid.DNS_LABEL },
      ]) {
        const run = await workspaces.runTemplate(shared, own.page, platform.id, template.id, survey, RUN_MS, `${LABEL}: refusal`);
        const last = JSON.parse(workspaces.lastLine(run.lines));
        expect(run.task.status, `${LABEL}: a refused survey ends in error`).toBe("error");
        expect(Object.keys(last), `${LABEL}: the refusal line holds exactly workspace and refused`).toEqual(["workspace", "refused"]);
      }
    });

    test("monitoring: apply with every kind on puts the target in Checkmk and Prometheus", async ({ browser }) => {
      test.setTimeout(resolveTimeout(2 * RUN_MS + SCRAPE_MS));
      const outcome = await monitor("apply", "apply all on");
      expect(outcome).toEqual({ checkmk: true, prometheus: true });
      expect(await monitor("apply", "second apply"), `${LABEL}: a second apply reports the same outcome`).toEqual(outcome);
      const context = await browser.newContext({ ignoreHTTPSErrors: true });
      try {
        const page = await context.newPage();
        await signIn(page, `${prometheusBaseUrl}/`, adminUsername, adminPassword);
        await expect
          .poll(
            async () => ({
              traffic: (await seriesOf(page, TRAFFIC_SERIES)).length > 0,
              health: (await seriesOf(page, HEALTH_SERIES)).length > 0,
            }),
            { timeout: resolveTimeout(SCRAPE_MS), intervals: [POLL_MS] },
          )
          .toEqual({ traffic: true, health: true });
      } finally {
        await context.close();
      }
    });

    test("monitoring: the administrator finds the target in /workspaces with green checks", async ({ browser }) => {
      test.setTimeout(resolveTimeout(SCRAPE_MS + 4 * REQUEST_MS));
      const context = await browser.newContext({ ignoreHTTPSErrors: true });
      try {
        const page = await context.newPage();
        await signIn(page, `${checkmkBaseUrl}/${checkmkSite}/check_mk/`, adminUsername, adminPassword);
        const [host] = (await checkmkHosts(page)).filter(
          (entry) => entry.extensions.attributes.labels.instance === instance.target.address,
        );
        expect(host, `${LABEL}: /workspaces/${workspace} must hold the target`).toBeTruthy();
        expect(host.extensions.attributes.labels.workspace).toBe(workspace);
        await expect
          .poll(
            async () => {
              const response = await page.request.get(
                `${checkmkBaseUrl}/${checkmkSite}/check_mk/api/1.0/objects/host/${encodeURIComponent(host.id)}/collections/services?columns=state&columns=description`,
                { headers: { Accept: "application/json" }, timeout: resolveTimeout(REQUEST_MS) },
              );
              const services = (await response.json()).value || [];
              return services.length > 0 && services.every((service) => service.extensions.state === 0);
            },
            { timeout: resolveTimeout(SCRAPE_MS), intervals: [POLL_MS] },
          )
          .toBe(true);
      } finally {
        await context.close();
      }
    });

    test("monitoring: agent and traffic off drop the agent and the traffic series only", async ({ browser }) => {
      test.setTimeout(resolveTimeout(DEPLOY_MS + RUN_MS + 2 * SCRAPE_MS));
      instance = await workspaces.deployToSharedTarget(shared, own, { roles: ["web-app-prometheus"], hostVars: { ...monitored, ...AGENT_AND_TRAFFIC_OFF } }, LABEL);
      expect(await monitor("apply", "apply agent and traffic off")).toEqual({ checkmk: true, prometheus: true });
      const context = await browser.newContext({ ignoreHTTPSErrors: true });
      try {
        const page = await context.newPage();
        await signIn(page, `${prometheusBaseUrl}/`, adminUsername, adminPassword);
        await expect.poll(async () => (await seriesOf(page, TRAFFIC_SERIES)).length, { timeout: resolveTimeout(SCRAPE_MS), intervals: [POLL_MS] }).toBe(0);
        expect((await seriesOf(page, HEALTH_SERIES)).length, `${LABEL}: ${HEALTH_SERIES} must still arrive`).toBeGreaterThan(0);
        await signIn(page, `${checkmkBaseUrl}/${checkmkSite}/check_mk/`, adminUsername, adminPassword);
        const [host] = (await checkmkHosts(page)).filter(
          (entry) => entry.extensions.attributes.labels.instance === instance.target.address,
        );
        expect(host.extensions.attributes.tag_agent, `${LABEL}: agent off leaves no agent data source`).toBe("no-agent");
      } finally {
        await context.close();
      }
    });

    test("monitoring: an account without the administrator role sees no customer host or series", async ({ browser }) => {
      test.setTimeout(resolveTimeout(6 * REQUEST_MS));
      const context = await browser.newContext({ ignoreHTTPSErrors: true });
      try {
        const page = await context.newPage();
        await signIn(page, `${checkmkBaseUrl}/${checkmkSite}/check_mk/`, biberUsername, biberPassword);
        const query = encodeURIComponent(JSON.stringify({ op: "~", left: "name", right: "^ws-" }));
        await expectRefused(
          page,
          `${checkmkBaseUrl}/${checkmkSite}/check_mk/api/1.0/domain-types/host/collections/all?query=${query}`,
          workspace,
        );
        await signIn(page, `${prometheusBaseUrl}/`, biberUsername, biberPassword);
        await expectRefused(page, `${prometheusBaseUrl}/api/v1/query?query=up`, workspace);
      } finally {
        await context.close();
      }
    });

    test("monitoring: remove clears Checkmk and Prometheus and a second remove changes nothing", async ({ browser }) => {
      test.setTimeout(resolveTimeout(2 * RUN_MS + SCRAPE_MS));
      expect(await monitor("remove", "remove")).toEqual({ checkmk: false, prometheus: false });
      expect(await monitor("remove", "second remove"), `${LABEL}: removing an unknown host changes nothing`).toEqual({
        checkmk: false,
        prometheus: false,
      });
      const context = await browser.newContext({ ignoreHTTPSErrors: true });
      try {
        const page = await context.newPage();
        await signIn(page, `${checkmkBaseUrl}/${checkmkSite}/check_mk/`, adminUsername, adminPassword);
        expect(await checkmkHosts(page), `${LABEL}: remove must drop the workspace folder`).toEqual([]);
      } finally {
        await context.close();
      }
    });
  });
};
