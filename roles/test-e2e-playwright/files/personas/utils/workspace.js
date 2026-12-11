const crypto = require("node:crypto");
const { expect } = require("@playwright/test");
const { resolveTimeout } = require("../../timeouts");
const { requireDotenvValue } = require("./dotenv");
const { apiFetchOnion } = require("./onion");

const TASK_FINISHED = new Set(["success", "error", "stopped", "rejected"]);
const WORKSPACE_TEMPLATE = "workspace";
const WORKSPACE_RUN_MS = 30 * 60_000;
const WORKSPACE_RESULT_LINE = /^\{"(?:alias|destroyed)"/;
const RUNNER_EXIT_TRAILER = "Unable to launch the application. Please contact your system administrator for assistance.";
const ANSI = new RegExp(`${String.fromCharCode(27)}\\[[0-9;]*[A-Za-z]`, "g");
const REQUEST_MS = 30_000;
// Exception: Semaphore saves a task's status at once but its output only on a 500 ms batch ticker (TaskPool.handleLogs), so a read right after a finished status can miss the last lines.
const OUTPUT_SETTLE_MS = 2_000;
// Semaphore flushes task output every 500 ms; 15 rereads 2 s apart outlast any flush and still end a stuck read.
const OUTPUT_SETTLE_READS = 15;
const IPV4_NETWORK = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\/(\d{1,2})$/;
const SMALLEST_TARGET_PREFIX = 30;

/**
 * Args:
 *   raw: the raw value of the variable.
 *   name: the variable name the error names.
 *
 * Returns:
 *   The boolean the dotenv flag carries; anything but "true" or "false" throws.
 */
function strictFlag(raw, name) {
  const value = requireDotenvValue(raw, name);
  if (value !== "true" && value !== "false") {
    throw new Error(`${name} must be "true" or "false", got ${JSON.stringify(value)}`);
  }
  return value === "true";
}

/**
 * Args:
 *   workspace: the workspace id.
 *   action: the WORKSPACE_ACTION of the `workspace` template.
 *
 * Returns:
 *   The survey answers of that action; apply runs the latest core without
 *   targets and without the platform provider secrets.
 */
function workspaceSurvey(workspace, action) {
  return action === "apply"
    ? {
        WORKSPACE: workspace,
        WORKSPACE_ACTION: action,
        WORKSPACE_CORE_VERSION: "latest",
        WORKSPACE_TARGETS: "",
        WORKSPACE_PLATFORM_TOKENS: "false",
      }
    : { WORKSPACE: workspace, WORKSPACE_ACTION: action };
}

/**
 * Args:
 *   request: a Playwright request context.
 *   url: the Semaphore API URL.
 *   options: `method`, `headers` and `data` of the call.
 *
 * Returns:
 *   The response, whatever its status; a failed call throws only the first
 *   line of its error, since the call log below it lists the Authorization header.
 */
async function semaphoreFetch(request, url, options) {
  try {
    return await apiFetchOnion(request, url, { ...options, failOnStatusCode: false, timeout: resolveTimeout(REQUEST_MS) });
  } catch (error) {
    // eslint-disable-next-line preserve-caught-error -- the call log of the cause lists the Authorization header
    throw new Error(`Semaphore ${options.method} ${new URL(url).pathname} failed: ${String(error.message).split("\n")[0]}`);
  }
}

/**
 * The call names `method: "password"`: without it Semaphore tries LDAP first
 * and an LDAP dial, bind or search error refuses the local account with 401.
 * Semaphore answers 401 to every password login while
 * SEMAPHORE_PASSWORD_LOGIN_DISABLED is set.
 *
 * Args:
 *   request: a Playwright request context, signed in to Semaphore by this call.
 *   baseUrl: the base URL of Semaphore.
 *   username: the local login name.
 *   password: the local password.
 */
async function semaphorePasswordSignIn(request, baseUrl, username, password) {
  const login = await semaphoreFetch(request, `${baseUrl}/api/auth/login`, {
    method: "POST",
    data: { auth: username, password, method: "password" },
  });
  expect(login.status(), `Semaphore must sign the local account ${username} in with its password`).toBe(204);
}

/**
 * Args:
 *   request: a Playwright request context.
 *   baseUrl: the base URL of Semaphore.
 *   token: an API token minted with `semaphore user token create`.
 *
 * Returns:
 *   Semaphore's record of the account the token belongs to.
 */
async function semaphoreTokenAccount(request, baseUrl, token) {
  expect(Boolean(token), "the deploy must hand over the break-glass API token from `semaphore user token create`").toBe(true);
  const me = await semaphoreFetch(request, `${baseUrl}/api/user`, {
    method: "GET",
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(me.status(), "Semaphore must accept the break-glass API token on /api/user").toBe(200);
  return me.json();
}

/**
 * Args:
 *   request: a Playwright request context, signed in to Semaphore by this call.
 *   account: `baseUrl`, and the break-glass `username`, `password` and `token`.
 *
 * Returns:
 *   The headers every later Semaphore API call of the session sends.
 */
async function signInSemaphoreBreakglass(request, account) {
  const options = await semaphoreFetch(request, `${account.baseUrl}/api/auth/login`, { method: "GET" });
  expect(options.status(), "Semaphore must describe its login options").toBe(200);
  if ((await options.json()).login_with_password) {
    await semaphorePasswordSignIn(request, account.baseUrl, account.username, account.password);
    return {};
  }
  const me = await semaphoreTokenAccount(request, account.baseUrl, account.token);
  expect(me.username, "the break-glass API token must belong to the break-glass account").toBe(account.username);
  return { Authorization: `Bearer ${account.token}` };
}

/**
 * Args:
 *   request: a Playwright request context, signed in by this call.
 *   account: the account of `signInSemaphoreBreakglass`.
 *   projectName: the Semaphore project the session works in.
 *   templateName: the template of that project the session runs.
 *
 * Returns:
 *   `call(method, route, data)`, which parses the answer and fails on a status
 *   that is not ok, with the `projectId` and `templateId` of the named template.
 */
async function breakglassSession(request, account, projectName, templateName) {
  const headers = await signInSemaphoreBreakglass(request, account);
  const call = async (method, route, data) => {
    const response = await semaphoreFetch(request, `${account.baseUrl}/api${route}`, { method, headers, data });
    expect(response.ok(), `Semaphore ${method} /api${route} answered ${response.status()}`).toBe(true);
    const body = await response.text();
    return body ? JSON.parse(body) : null;
  };
  const project = (await call("GET", "/projects")).find((candidate) => candidate.name === projectName);
  expect(project, `Semaphore must hold the project ${projectName}`).toBeTruthy();
  const template = (await call("GET", `/project/${project.id}/templates`)).find(
    (candidate) => candidate.name === templateName,
  );
  expect(template, `${projectName} must hold the template ${templateName}`).toBeTruthy();
  return { call, projectId: project.id, templateId: template.id };
}

/**
 * Args:
 *   sem: a session of `breakglassSession`.
 *   environment: the survey answers, null for a task without any.
 *   runMs: the longest the task may run, before timeout scaling.
 *   intervalMs: the interval between two status reads.
 *   what: the task the failure message names.
 *
 * Returns:
 *   `id`, `status` and the output `lines` of the finished task.
 */
async function runTemplateTask(sem, environment, runMs, intervalMs, what) {
  const task = await sem.call("POST", `/project/${sem.projectId}/tasks`, {
    template_id: sem.templateId,
    ...(environment ? { environment: JSON.stringify(environment) } : {}),
  });
  let state;
  await expect
    .poll(
      async () => {
        state = await sem.call("GET", `/project/${sem.projectId}/tasks/${task.id}`);
        return TASK_FINISHED.has(state.status);
      },
      { timeout: resolveTimeout(runMs), intervals: [intervalMs], message: `${what} task ${task.id} must finish` },
    )
    .toBe(true);
  const lines = (await settledOutput(() => sem.call("GET", `/project/${sem.projectId}/tasks/${task.id}/output`))).map(
    (line) => line.output,
  );
  return { id: task.id, status: state.status, lines };
}

/**
 * Args:
 *   read: answers the `/output` entries of a finished task.
 *   pauseMs: the wait between two reads.
 *   sleep: waits the given milliseconds.
 *   maxReads: the most reads after the first; the last one is returned when they never settle.
 *
 * Returns:
 *   The entries of the first read that the read `pauseMs` later repeats in number,
 *   else the entries of the last allowed read.
 */
async function settledOutput(
  read,
  pauseMs = OUTPUT_SETTLE_MS,
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  maxReads = OUTPUT_SETTLE_READS,
) {
  let entries = await read();
  for (let reads = 0; reads < maxReads; reads += 1) {
    await sleep(pauseMs);
    const again = await read();
    if (again.length === entries.length) {
      return again;
    }
    entries = again;
  }
  return entries;
}

/**
 * Args:
 *   output: the entries of a task's `/output`, each with its `output` text.
 *
 * Returns:
 *   The trimmed, non-blank lines the application printed, without the
 *   trailer a Semaphore runner appends after a non-zero exit.
 */
function appLines(output) {
  const lines = output.map((line) => String(line.output).trim()).filter(Boolean);
  return lines.at(-1) === RUNNER_EXIT_TRAILER ? lines.slice(0, -1) : lines;
}

/**
 * Args:
 *   sem: a session of `breakglassSession` on the `workspace` template.
 *   workspace: the workspace id.
 *   action: the WORKSPACE_ACTION to run.
 *   intervalMs: the interval between two status reads.
 *
 * Returns:
 *   The finished task, as `runTemplateTask` returns it.
 */
function runWorkspaceTask(sem, workspace, action, intervalMs) {
  return runTemplateTask(sem, workspaceSurvey(workspace, action), WORKSPACE_RUN_MS, intervalMs, `workspace ${action}`);
}

/**
 * Args:
 *   run: a finished workspace task.
 *   workspace: the workspace id.
 *   action: the WORKSPACE_ACTION the task ran.
 *
 * Returns:
 *   The run, once its success is asserted.
 */
function expectWorkspaceSuccess(run, workspace, action) {
  expect(run.status, `workspace ${action} task ${run.id} of ws-${workspace} must succeed; its output is in Semaphore`).toBe(
    "success",
  );
  return run;
}

/**
 * Args:
 *   request: a Playwright request context.
 *   openbao: `baseUrl`, `roleId` and `secretId` of the Playwright AppRole.
 *   mount: the KV v2 mount.
 *   path: the secret path below the mount.
 *
 * Returns:
 *   The `status` of the read and the `data` of the newest version, null
 *   unless it answered 200; the AppRole token is revoked afterwards.
 */
async function openbaoRead(request, openbao, mount, path) {
  const login = await request.post(`${openbao.baseUrl}/v1/auth/approle/login`, {
    data: { role_id: openbao.roleId, secret_id: openbao.secretId },
    failOnStatusCode: false,
    timeout: resolveTimeout(REQUEST_MS),
  });
  expect(login.status(), "OpenBao must accept the Playwright AppRole").toBe(200);
  const headers = { "X-Vault-Token": (await login.json()).auth.client_token };
  try {
    const read = await request.get(`${openbao.baseUrl}/v1/${mount}/data/${path}`, {
      headers,
      failOnStatusCode: false,
      timeout: resolveTimeout(REQUEST_MS),
    });
    return { status: read.status(), data: read.status() === 200 ? (await read.json()).data.data : null };
  } finally {
    const revoke = await request.post(`${openbao.baseUrl}/v1/auth/token/revoke-self`, {
      headers,
      failOnStatusCode: false,
      timeout: resolveTimeout(REQUEST_MS),
    });
    expect(revoke.status(), "the OpenBao token of the spec must be revoked").toBe(204);
  }
}

/**
 * Args:
 *   request: a Playwright request context, signed in to Semaphore by this call.
 *   openbao: `baseUrl`, `roleId`, `secretId` and `mount` of the Playwright AppRole.
 *   semaphore: `baseUrl` of Semaphore and the `breakglassPath` of its login below the mount.
 *   projectName: the Semaphore project the session works in.
 *   templateName: the template of that project the session runs.
 *
 * Returns:
 *   The `breakglassSession` of the break-glass login OpenBao holds: its
 *   `username` and `password`, and its API `token` while the deploy minted one.
 */
async function vaultedBreakglassSession(request, openbao, semaphore, projectName, templateName) {
  const login = await openbaoRead(request, openbao, openbao.mount, semaphore.breakglassPath);
  expect(login.status, `OpenBao must hand the Playwright AppRole the break-glass login ${openbao.mount}/${semaphore.breakglassPath}`).toBe(200);
  return breakglassSession(request, { ...semaphore, ...login.data }, projectName, templateName);
}

function sshString(bytes) {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(bytes.length);
  return Buffer.concat([length, bytes]);
}

/**
 * Returns:
 *   A fresh ed25519 public key in OpenSSH form, whose private half nobody keeps.
 */
function sshEd25519PublicLine() {
  const { publicKey } = crypto.generateKeyPairSync("ed25519");
  const raw = Buffer.from(publicKey.export({ format: "jwk" }).x, "base64url");
  return `ssh-ed25519 ${Buffer.concat([sshString(Buffer.from("ssh-ed25519")), sshString(raw)]).toString("base64")}`;
}

/**
 * Args:
 *   networks: the decoded services.semaphore.workspaces.private_targets.
 *   label: the persona label the assertion message names.
 *
 * Returns:
 *   The last usable IPv4 address of the first network wide enough to hold
 *   one, an address workspace apply accepts as a target.
 */
function targetAddressIn(networks, label) {
  const network = networks
    .map((candidate) => IPV4_NETWORK.exec(candidate))
    .find((match) => match && Number(match[5]) <= SMALLEST_TARGET_PREFIX);
  expect(
    network,
    `${label}: services.semaphore.workspaces.private_targets must name an IPv4 network of /${SMALLEST_TARGET_PREFIX} or wider (names: ${networks.join(", ") || "none"})`,
  ).toBeTruthy();
  const base = network.slice(1, 5).reduce((sum, octet) => sum * 256 + Number(octet), 0);
  const size = 2 ** (32 - Number(network[5]));
  const last = base - (base % size) + size - 2;
  return [24, 16, 8, 0].map((shift) => Math.floor(last / 2 ** shift) % 256).join(".");
}

module.exports = {
  ANSI,
  TASK_FINISHED,
  WORKSPACE_RESULT_LINE,
  WORKSPACE_RUN_MS,
  WORKSPACE_TEMPLATE,
  appLines,
  breakglassSession,
  expectWorkspaceSuccess,
  openbaoRead,
  runTemplateTask,
  runWorkspaceTask,
  semaphoreFetch,
  semaphorePasswordSignIn,
  semaphoreTokenAccount,
  settledOutput,
  signInSemaphoreBreakglass,
  sshEd25519PublicLine,
  strictFlag,
  targetAddressIn,
  vaultedBreakglassSession,
  workspaceSurvey,
};
