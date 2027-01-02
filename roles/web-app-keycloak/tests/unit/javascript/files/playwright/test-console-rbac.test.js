const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const Module = require("node:module");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-keycloak/tests/e2e/playwright/test-console-rbac.js");
const PERSONAS = path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas");
const BASE = "http://auth.abcdefghijklmnop.onion";
const USER_MANAGER = "/console/user-manager";
const AUDITOR = "/console/auditor";
const IMPERSONATOR = "/console/impersonator";
const OTHER_APP = "/roles/web-app-nextcloud/user";
const OTHER_AUDITOR = "/roles/web-app-grafana/auditor";
const LOST = "apiRequestContext.fetch: Proxy connection timed out\nCall log:\n  - Authorization: Bearer probe-token";
const CLOSED = "apiRequestContext.fetch: Target page, context or browser has been closed";
const FIRST_TEST = "biber without a console role";
const BOUNDED = { timeout: 10_000 };

Object.assign(process.env, {
  PLAYWRIGHT_NETWORK_SUFFIXES: JSON.stringify({ tor: ".onion" }),
  PLAYWRIGHT_TIMEOUT_FACTOR: "0.001",
  ISSUER_BASE_URL: BASE,
  KEYCLOAK_REALM_NAME: "main",
  SUPER_ADMIN_USERNAME: "superadmin",
  SUPER_ADMIN_PASSWORD: "probe-secret",
  ADMIN_USERNAME: "administrator",
  BIBER_USERNAME: "biber",
  BIBER_PASSWORD: "probe-secret",
  CONSOLE_GROUP_USER_MANAGER: USER_MANAGER,
  CONSOLE_GROUP_AUDITOR: AUDITOR,
  CONSOLE_GROUP_IMPERSONATOR: IMPERSONATOR,
});

const loadModule = Module._load;
Module._load = function (request, ...rest) {
  return request === "@playwright/test" ? {} : loadModule.call(this, request, ...rest);
};
const personas = require(PERSONAS);
Module._load = loadModule;

/**
 * Args:
 *   body: value the response's `json()` resolves to.
 *   status: HTTP status of the response.
 *
 * Returns:
 *   A Playwright APIResponse double.
 */
function response(body, status = 200) {
  return { ok: () => status < 300, status: () => status, text: async () => JSON.stringify(body), json: async () => body };
}

function deferred() {
  const handle = {};
  handle.promise = new Promise((resolve, reject) => Object.assign(handle, { resolve, reject }));
  return handle;
}

/**
 * Args:
 *   held: paths of the groups biber is in, changed by every join and leave.
 *   audit: `events`, the impersonations the realm recorded, newest first, and `off`, whether it records no further one.
 *
 * Returns:
 *   The realm as a function from a request, as `<method> <path>`, and its options to the response. Biber's token opens what his groups grant, every other token opens all. A leave drops every group of the same name, as Keycloak 26.8.2 does for LDAP role groups.
 */
function realm(held, audit) {
  const grant = (token, groups) => {
    const allowed = token !== "Bearer biber" || groups.some((group) => held.has(group));
    return allowed ? response({ redirect: "/realms/main/account" }) : response(null, 403);
  };
  const impersonate = (token) => {
    const answer = grant(token, [IMPERSONATOR]);
    if (answer.ok() && !audit.off) {
      audit.events.unshift({ time: audit.events.length + 1, details: { impersonator: token.replace("Bearer ", "") } });
    }
    return answer;
  };
  const join = (token, group) => {
    held.add(group);
    return response(null, 204);
  };
  const leave = (token, group) => {
    for (const other of [...held]) if (path.posix.basename(other) === path.posix.basename(group)) held.delete(other);
    return response(null, 204);
  };
  const routes = [
    [/^GET \/users\/biber\/groups\?/, () => response([...held].map((group) => ({ id: group, path: group })))],
    [/^PUT \/users\/biber\/groups\/(.+)$/, join],
    [/^DELETE \/users\/biber\/groups\/(.+)$/, leave],
    [/^GET \/group-by-path(\/.+)$/, (token, group) => response({ id: group })],
    [/^GET \/users\?username=([^&]+)/, (token, name) => response([{ id: name, username: name }])],
    [/^GET \/users\?max=/, (token) => grant(token, [USER_MANAGER, AUDITOR, IMPERSONATOR])],
    [/^GET \/events\?type=IMPERSONATE&user=administrator&/, () => response(audit.events)],
    [/^GET \/events\?/, (token) => grant(token, [AUDITOR])],
    [/^POST \/users$/, (token) => grant(token, [USER_MANAGER])],
    [/^POST \/users\/administrator\/impersonation$/, impersonate],
  ];
  return (request, { form, headers }) => {
    if (form) return response({ access_token: form.username });
    const [pattern, answer] = routes.find(([candidate]) => candidate.test(request));
    return answer(headers.Authorization, pattern.exec(request)[1]);
  };
}

/**
 * Args:
 *   members: paths of the groups the deployment put biber in.
 *   transport: called per request, as `<method> <path>`, with "send" before the realm sees it and with "answer" once the realm processed it; a throw loses the request or its answer, a promise holds it up.
 *
 * Returns:
 *   `browser`, whose contexts reach the realm; `held`, the paths of biber's groups; `seen`, every request the realm processed; and `audit`, what the realm records of impersonations.
 */
function platform(members, transport = () => {}) {
  const held = new Set(members);
  const seen = [];
  const open = new Set();
  const audit = { events: [], off: false };
  const answerTo = realm(held, audit);
  const send = async (context, url, { method, ...opts }) => {
    const request = `${method} ${url.replace(`${BASE}/admin/realms/main`, "").replace(BASE, "")}`;
    await transport(request, "send");
    if (!open.has(context)) throw new Error(CLOSED);
    seen.push(request);
    const answer = answerTo(request, opts);
    await transport(request, "answer");
    return answer;
  };
  const newContext = async () => {
    const closed = deferred();
    closed.promise.catch(() => {});
    const context = {};
    const fetch = (url, opts) => Promise.race([closed.promise, send(context, url, opts)]);
    const verb = (method) => (url, opts) => fetch(url, { ...opts, method });
    context.request = { fetch, get: verb("GET"), post: verb("POST"), put: verb("PUT"), delete: verb("DELETE") };
    context.close = async () => {
      open.delete(context);
      closed.reject(new Error(CLOSED));
    };
    open.add(context);
    return context;
  };
  return { browser: { newContext, contexts: () => [...open] }, held, seen, audit };
}

const lose = () => {
  throw new Error(LOST);
};
const hang = () => new Promise(() => {});

/**
 * Args:
 *   last: the request whose answer is the last thing to get through.
 *   fail: what becomes of every request after that, `lose` or `hang`.
 *
 * Returns:
 *   `transport` for `platform`, and `recover`, which ends the outage for good.
 */
function outageAfter(last, fail) {
  const state = { last, down: false };
  return {
    transport: (request, phase) => {
      if (state.down) return fail();
      state.down = request === state.last && phase === "answer";
      return undefined;
    },
    recover: () => Object.assign(state, { last: null, down: false }),
  };
}

/**
 * Args:
 *   browser: browser double from `platform`.
 *
 * Returns:
 *   The spec loaded as in a fresh Playwright worker, which remembers nothing of an earlier one: `run(title)`, the run of the test whose title starts with `title`; `afterAll()`, the run of the group's afterAll hooks; and `warnings`, the lines the spec logged.
 */
function worker(browser) {
  const tests = [];
  const hooks = [];
  const warnings = [];
  const playwrightTest = Object.assign((title, body) => tests.push({ title, body }), {
    describe: { serial: (title, body) => body() },
    afterAll: (hook) => hooks.push(hook),
  });
  const expect = (value, message) => ({
    toBe: (wanted) => assert.equal(value, wanted, message),
    toBeTruthy: () => assert.ok(value, message),
    toBeGreaterThan: (floor) => assert.ok(value > floor, message),
    toContain: (wanted) => assert.ok(value.includes(wanted), message),
  });
  const globals = { console: { warn: (line) => warnings.push(line) }, setTimeout, clearTimeout };
  loadInternals(
    SPEC,
    [],
    {
      "@playwright/test": { test: playwrightTest, expect },
      "./timeouts": { resolveTimeout: (ms) => ms / 100 },
      "./personas": personas,
    },
    globals,
  );
  globals.module.exports.register();
  return {
    run: (title) => tests.find((entry) => entry.title.startsWith(title)).body({ browser }),
    afterAll: async () => {
      for (const hook of hooks) await hook({ browser });
    },
    warnings,
  };
}

/**
 * Args:
 *   hung: the request of the auditor test that hangs, as `<method> <path>`, until afterAll ended.
 *
 * Returns:
 *   `held`, biber's groups when afterAll ended, and `late`, the requests the realm processed after that.
 */
async function cutOffAt(hung) {
  const reached = deferred();
  const gate = deferred();
  const { browser, held, seen } = platform([], (request, phase) => {
    if (request !== hung || phase !== "send") return undefined;
    reached.resolve();
    return gate.promise;
  });
  const { run, afterAll } = worker(browser);
  const cutOff = run("auditor").catch(() => {});
  await reached.promise;
  await afterAll();
  const heldAtEnd = [...held];
  const processed = seen.length;
  gate.resolve();
  await cutOff;
  return { held: heldAtEnd, late: seen.slice(processed) };
}

test("every console check passes although Tor loses every other request", async () => {
  let sent = 0;
  const { browser, held } = platform([], (request, phase) => {
    if (phase !== "send") return;
    sent += 1;
    if (sent % 2 === 1) throw new Error("apiRequestContext.fetch: Socks5 proxy rejected connection - Failure");
  });
  const { run } = worker(browser);
  for (const title of [FIRST_TEST, "user-manager", "auditor", "impersonator"]) await run(title);
  assert.deepEqual([...held], []);
});

test("an impersonation of an earlier run never stands in for one the realm did not record", async () => {
  const { browser, audit } = platform([]);
  await worker(browser).run("impersonator");
  await worker(browser).run("impersonator");
  audit.off = true;
  await assert.rejects(worker(browser).run("impersonator"), /the realm must record this impersonation, not only an earlier one/);
});

test("a group the cleanup could not leave is left in afterAll, so the retry finds biber as the deployment made him", async () => {
  const outage = outageAfter("POST /users", lose);
  const { browser, held } = platform([OTHER_APP], outage.transport);
  const { run, afterAll, warnings } = worker(browser);
  await run("auditor");
  assert.deepEqual([...held], [OTHER_APP, AUDITOR]);
  assert.match(warnings.join("\n"), /biber may still be in \/console\/auditor .*Proxy connection timed out/);
  assert.doesNotMatch(warnings.join("\n"), /Bearer/);

  outage.recover();
  await afterAll();
  assert.deepEqual([...held], [OTHER_APP]);
  await worker(browser).run(FIRST_TEST);
});

test("a group the cleanup could not leave is left before the next join", async () => {
  const outage = outageAfter("GET /events?max=1", lose);
  const { browser, held } = platform([], outage.transport);
  const { run } = worker(browser);
  await run("user-manager");
  assert.deepEqual([...held], [USER_MANAGER]);

  outage.recover();
  await run("auditor");
  assert.deepEqual([...held], []);
});

test("a cleanup that fails does not hide why the test failed", async () => {
  const { browser } = platform([USER_MANAGER], outageAfter("POST /users", lose).transport);
  await assert.rejects(worker(browser).run("auditor"), /auditor must not create users/);
});

test("a failed join is undone once it was sent, and never takes a group the deployment gave biber", async () => {
  const unanswered = platform([], (request, phase) => {
    if (request.startsWith("PUT ") && phase === "answer") throw new Error(LOST);
  });
  const joining = worker(unanswered.browser);
  await assert.rejects(joining.run("auditor"), /Proxy connection timed out/);
  await joining.afterAll();
  assert.deepEqual([...unanswered.held], []);

  const outage = outageAfter(`GET /group-by-path${AUDITOR}`, lose);
  const granted = platform([AUDITOR], outage.transport);
  const refused = worker(granted.browser);
  await assert.rejects(refused.run("auditor"), /Proxy connection timed out/);
  outage.recover();
  await refused.afterAll();
  assert.deepEqual([...granted.held], [AUDITOR]);
  await assert.rejects(worker(granted.browser).run(FIRST_TEST), /a user without a console role must not list users/);
});

test("a test the timeout cut off after its join leaves no group behind", BOUNDED, async () => {
  assert.deepEqual(await cutOffAt("GET /events?max=1"), { held: [], late: [] });
});

test("a test the timeout cut off before its join cannot join once afterAll ended", BOUNDED, async () => {
  assert.deepEqual(await cutOffAt("POST /realms/master/protocol/openid-connect/token"), { held: [], late: [] });
});

test("a cleanup that hangs ends at its deadline, and afterAll leaves the group", BOUNDED, async () => {
  const outage = outageAfter("POST /users", hang);
  const { browser, held } = platform([], outage.transport);
  const { run, afterAll, warnings } = worker(browser);
  await run("auditor");
  assert.match(warnings.join("\n"), /the cleanup exceeded its deadline/);

  outage.recover();
  await afterAll();
  assert.deepEqual([...held], []);
});

test("another app's auditor group that a leave cut off halfway dropped is joined back by the next leave", BOUNDED, async () => {
  const outage = outageAfter(`DELETE /users/biber/groups/${AUDITOR}`, hang);
  const { browser, held } = platform([OTHER_AUDITOR], outage.transport);
  const { run, afterAll } = worker(browser);
  await run("auditor");
  assert.deepEqual([...held], []);

  outage.recover();
  await afterAll();
  assert.deepEqual([...held], [OTHER_AUDITOR]);
});
