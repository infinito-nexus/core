const { isDeepStrictEqual } = require("node:util");

const REQUEST_MS = 30_000;
const SESSION_COOKIE = "n8n-auth=";
const NODES = { Start: "n8n-nodes-base.manualTrigger", Greet: "n8n-nodes-base.set" };

/**
 * @param {string} base origin of the n8n API.
 * @param {string} emailOrLdapLoginId account of the owner.
 * @param {string} password of that account.
 * Returns: a caller of the API in that session, which throws on every status but 200.
 */
async function login(base, emailOrLdapLoginId, password) {
  const call = async (method, route, body, cookie) => {
    const response = await fetch(`${base}/rest${route}`, {
      method,
      headers: { ...(cookie && { cookie }), ...(body && { "content-type": "application/json" }) },
      body: body && JSON.stringify(body),
      signal: AbortSignal.timeout(REQUEST_MS),
    });
    const text = await response.text();
    if (response.status !== 200) throw new Error(`${method} ${route} answered ${response.status}: ${text}`);
    return { value: JSON.parse(text), cookies: response.headers.getSetCookie() };
  };
  const { cookies } = await call("POST", "/login", { emailOrLdapLoginId, password });
  const session = cookies.find((cookie) => cookie.startsWith(SESSION_COOKIE)).split(";", 1)[0];
  return async (method, route, body) => (await call(method, route, body, session)).value.data;
}

function filterOf(fields) {
  return `?filter=${encodeURIComponent(JSON.stringify(fields))}`;
}

/**
 * @param {function(string, string, object=): Promise<object>} n8n see login.
 * @param {string} name of the workflow and its test data.
 * Returns: nothing; throws unless n8n holds that workflow once, as a draft with
 * the expected nodes, and one execution of it that ended well with the test data.
 */
async function check(n8n, name) {
  const found = (await n8n("GET", `/workflows${filterOf({ name })}`)).filter((workflow) => workflow.name === name);
  if (found.length !== 1) throw new Error(`n8n holds ${found.length} workflows named ${name}`);
  const [{ id }] = found;
  const { active, activeVersionId, isArchived, nodes } = await n8n("GET", `/workflows/${id}`);
  if (active || activeVersionId !== null || isArchived) {
    throw new Error(`${name} is no draft: ${JSON.stringify({ active, activeVersionId, isArchived })}`);
  }
  const types = Object.fromEntries(nodes.map((node) => [node.name, node.type]));
  if (nodes.length !== Object.keys(NODES).length || !isDeepStrictEqual(types, NODES)) {
    throw new Error(`${name} holds other nodes: ${JSON.stringify(types)}`);
  }
  const { results } = await n8n("GET", `/executions${filterOf({ workflowId: id })}`);
  if (results.length !== 1 || results[0].status !== "success") {
    throw new Error(`${name} did not run once and well: ${JSON.stringify(results.map(({ status }) => status))}`);
  }
  const { data } = await n8n("GET", `/executions/${results[0].id}`);
  if (!data.includes(`"Hello ${name}"`)) throw new Error(`the run of ${name} did not greet its test data`);
}

/**
 * @param {function(string, string, object=): Promise<object>} n8n see login.
 * @param {string} prefix of every workflow this test builds.
 * Returns: nothing; n8n holds no workflow with that prefix any more.
 */
async function remove(n8n, prefix) {
  const listed = async () =>
    (await n8n("GET", `/workflows${filterOf({ name: prefix })}`)).filter(({ name }) => name.startsWith(prefix));
  for (const { id, isArchived } of await listed()) {
    if (!isArchived) await n8n("POST", `/workflows/${id}/archive`, {});
    await n8n("DELETE", `/workflows/${id}`);
  }
  const left = await listed();
  if (left.length) throw new Error(`n8n still holds ${left.map(({ name }) => name).join(", ")}`);
}

/**
 * @param {function(string, string, object=): Promise<object>} n8n see login.
 * @param {string} prefix see remove.
 * @param {string} name see check.
 * Returns: nothing; throws with the reasons of both steps, the second one also runs after a failure.
 */
async function checkAndRemove(n8n, prefix, name) {
  const steps = [() => check(n8n, name), () => remove(n8n, prefix)];
  const reasons = [];
  for (const step of steps) await step().catch(({ message }) => reasons.push(message));
  if (reasons.length) throw new Error(reasons.join("\n"));
}

async function main([mode, prefix, run]) {
  const { N8N_EMAIL, N8N_PASSWORD, N8N_URL } = process.env;
  const n8n = await login(N8N_URL, N8N_EMAIL, N8N_PASSWORD);
  await (mode === "check" ? checkAndRemove(n8n, prefix, `${prefix}${run}`) : remove(n8n, prefix));
}

if (require.main === undefined) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}

module.exports = { check, checkAndRemove, login, remove };
