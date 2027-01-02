const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/e2e/playwright/test-workspace-monitoring.js");
const WORKSPACE = "0b6f9c1e-3c55-4d0e-9a51-5f8f5f3f2a10";
const ADDRESS = "172.30.0.20";
const COMMIT = "a".repeat(40);
const LABEL = "pw";
const INSTANCE = { commit: COMMIT, target: { address: ADDRESS, hostKey: "ssh-ed25519 AAAA" } };

/**
 * Args:
 *   names: names of top-level functions of the spec.
 *   modules: further modules the spec requires, by request.
 *
 * Returns:
 *   An object holding each of them, loaded beside a fixture whose deploys carry `LABEL`.
 */
function load(names, modules = {}) {
  return loadInternals(
    SPEC,
    names,
    {
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./personas": { decodeDotenvQuotedValue: (value) => value, normalizeBaseUrl: (value) => value },
      "./workspace-fixture": { DEPLOY_ORDER: { SALES_ORDER: "PW1", LINE: "1", DNS_LABEL: LABEL } },
      ...modules,
    },
    {},
  );
}

/**
 * Args:
 *   value: an object of the spec's own context.
 *
 * Returns:
 *   The same content as an object of this context.
 */
function plain(value) {
  return JSON.parse(JSON.stringify(value));
}

/**
 * Args:
 *   env: the variables of the process environment the spec reads while it loads.
 *
 * Returns:
 *   The reason the setup of the spec skips its tests with, beside a fixture whose variant leaves the suite out.
 */
async function skipReason(env) {
  let setup;
  const describe = Object.assign((title, body) => body(), { configure: () => {} });
  const skip = (condition, reason) => {
    if (condition) {
      throw new Error(reason);
    }
  };
  const globals = {};
  Object.assign(process.env, env);
  loadInternals(
    SPEC,
    [],
    {
      "@playwright/test": {
        test: Object.assign(() => {}, { describe, skip, beforeAll: (body) => (setup = body), afterAll: () => {} }),
        expect: () => ({}),
      },
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./personas": { decodeDotenvQuotedValue: (value) => value, normalizeBaseUrl: (value) => value },
      "./workspace-fixture": {
        DEPLOY_ORDER: { DNS_LABEL: LABEL },
        skipUnlessWorkspaces: () => skip(true, "the suite is left out"),
      },
    },
    globals,
  );
  Object.keys(env).forEach((name) => delete process.env[name]);
  globals.module.exports.register({});
  return setup({}).then(
    () => null,
    (error) => error.message,
  );
}

test("the skip names the missing role before the missing suite", async () => {
  const platform = {
    CHECKMK_BASE_URL: "https://checkmk.example.org",
    CHECKMK_SITE: "cmk",
    PROMETHEUS_BASE_URL: "https://prometheus.example.org",
  };
  assert.equal(await skipReason(platform), "the suite is left out");
  for (const missing of Object.keys(platform)) {
    assert.match(await skipReason({ ...platform, [missing]: "" }), /deploys no web-app-checkmk or web-app-prometheus/, missing);
  }
});

test("apply sends the pinned commit and the DNS label the deploy took", () => {
  const { monitoringSurvey } = load(["monitoringSurvey"]);
  assert.deepEqual(plain(monitoringSurvey("apply", WORKSPACE, INSTANCE)), {
    WORKSPACE,
    MONITOR_ACTION: "apply",
    MONITOR_HOST: ADDRESS,
    INVENTORY_COMMIT: COMMIT,
    DNS_LABEL: LABEL,
  });
});

test("remove sends neither the commit nor the DNS label, which the template refuses there", () => {
  const { monitoringSurvey } = load(["monitoringSurvey"]);
  assert.deepEqual(plain(monitoringSurvey("remove", WORKSPACE, INSTANCE)), {
    WORKSPACE,
    MONITOR_ACTION: "remove",
    MONITOR_HOST: ADDRESS,
  });
});

test("the health and the traffic query each select their own series of an instance only", () => {
  const { HEALTH_SERIES, TRAFFIC_SERIES, seriesQuery } = load(["HEALTH_SERIES", "TRAFFIC_SERIES", "seriesQuery"]);
  const selected = (kind) => {
    const query = seriesQuery(`ws-${WORKSPACE}`, ADDRESS, kind);
    assert.ok(query.includes(`workspace="ws-${WORKSPACE}"`) && query.includes(`instance="${ADDRESS}"`));
    const name = new RegExp(`^(?:${/__name__=~"([^"]+)"/.exec(query)[1]})$`);
    return ["nginx_stack_up", "nginx_http_requests_total", "nginx_http_request_duration_seconds_bucket"].filter((series) => name.test(series));
  };
  assert.deepEqual(selected(HEALTH_SERIES), ["nginx_stack_up"]);
  assert.deepEqual(selected(TRAFFIC_SERIES), ["nginx_http_requests_total", "nginx_http_request_duration_seconds_bucket"]);
});

test("only a 401 or 403 that does not name the workspace counts as a refusal", async () => {
  const expect = (held, message) => ({
    toContain: (item) => assert.ok(held.includes(item), message),
    not: { toContain: (item) => assert.ok(!held.includes(item), message) },
  });
  const { expectRefused } = load(["expectRefused"], { "@playwright/test": { expect } });
  const workspace = `ws-${WORKSPACE}`;
  const answering = (status, body) => ({ request: { get: async () => ({ status: () => status, text: async () => body }) } });
  const url = "https://checkmk.example.org/hosts";
  for (const status of [401, 403]) {
    await expectRefused(answering(status, "refused"), url, workspace);
  }
  for (const [status, body] of [
    [200, '{"value": []}'],
    [404, ""],
    [500, ""],
    [502, "bad gateway"],
    [403, `no access to ${workspace}`],
  ]) {
    await assert.rejects(expectRefused(answering(status, body), url, workspace), assert.AssertionError, `${status} ${body}`);
  }
});

test("the host variables pin no application domain, so the instance serves the domain the template derives", () => {
  const { monitoredVars } = load(["monitoredVars"]);
  assert.deepEqual(plain(monitoredVars(INSTANCE.target)), { ansible_host: ADDRESS, ssh_host_key: INSTANCE.target.hostKey });
});
