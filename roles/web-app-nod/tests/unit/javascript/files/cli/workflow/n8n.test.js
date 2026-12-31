const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const { serve } = require("./_server");

const { check, checkAndRemove, login, remove } = require(path.resolve(__dirname, "../../../../../e2e/cli/workflow/n8n.js"));

const EMAIL = "owner@example.test";
const PASSWORD = "p".repeat(48);
const SESSION = "n8n-auth=owner-session";
const PREFIX = "small-";
const NAME = "small-r1";
const DRAFT = {
  id: "w1",
  name: NAME,
  active: false,
  activeVersionId: null,
  isArchived: false,
  nodes: [
    { name: "Start", type: "n8n-nodes-base.manualTrigger" },
    { name: "Greet", type: "n8n-nodes-base.set" },
  ],
};
const RUN = { id: "1", workflowId: "w1", status: "success", data: JSON.stringify([{ greeting: "1" }, `Hello ${NAME}`]) };

function without(record, ...fields) {
  return Object.fromEntries(Object.entries(record).filter(([field]) => !fields.includes(field)));
}

/**
 * @param {object} t test context, which stops the server again.
 * @param {{workflows: object[], executions: object[]}} state what n8n holds; removals change it.
 * Returns: a caller of the API of an n8n that holds it, signed in as its owner.
 */
async function n8nOf(t, state) {
  Object.assign(state, structuredClone(state));
  const answer = (method, { pathname, searchParams }) => {
    const [, , kind, id, action] = pathname.split("/");
    const filter = JSON.parse(searchParams.get("filter"));
    if (kind === "executions" && !id) {
      return { results: state.executions.filter(({ workflowId }) => workflowId === filter.workflowId).map((run) => without(run, "data")) };
    }
    if (kind === "executions") return state.executions.find((run) => run.id === id);
    if (!id) return state.workflows.filter(({ name }) => name.includes(filter.name)).map((workflow) => without(workflow, "nodes"));
    const workflow = state.workflows.find((candidate) => candidate.id === id);
    if (action === "archive") workflow.isArchived = true;
    if (method === "DELETE" && !workflow.isArchived) return undefined;
    if (method === "DELETE") state.workflows = state.workflows.filter((candidate) => candidate !== workflow);
    return workflow;
  };
  const port = await serve(t, async (request, body, response) => {
    const url = new URL(request.url, "http://n8n");
    if (url.pathname === "/rest/login") {
      const { emailOrLdapLoginId, password } = JSON.parse(body);
      if (emailOrLdapLoginId === EMAIL && password === PASSWORD) response.setHeader("set-cookie", `${SESSION}; Path=/; HttpOnly`);
      else response.statusCode = 401;
      return response.end('{"data":{}}');
    }
    const data = request.headers.cookie === SESSION ? answer(request.method, url) : undefined;
    if (data === undefined) response.statusCode = 400;
    return response.end(JSON.stringify({ data }));
  });
  const base = `http://127.0.0.1:${port}`;
  return { base, signIn: (password) => login(base, EMAIL, password) };
}

const OTHERS = { id: "w2", name: `the ${NAME}`, active: true, activeVersionId: "v1", isArchived: false, nodes: [] };

test("a draft with the expected nodes and one good run passes", async (t) => {
  const { signIn } = await n8nOf(t, { workflows: [OTHERS, DRAFT], executions: [RUN] });
  await check(await signIn(PASSWORD), NAME);
});

const FAULTS = [
  ["is missing", { workflows: [OTHERS], executions: [RUN] }, /holds 0 workflows/],
  ["is there twice", { workflows: [DRAFT, { ...DRAFT, id: "w3" }], executions: [RUN] }, /holds 2 workflows/],
  ["is active", { workflows: [{ ...DRAFT, active: true }], executions: [RUN] }, /no draft/],
  ["is published", { workflows: [{ ...DRAFT, activeVersionId: "v1" }], executions: [RUN] }, /no draft/],
  ["is archived", { workflows: [{ ...DRAFT, isArchived: true }], executions: [RUN] }, /no draft/],
  ["lacks a node", { workflows: [{ ...DRAFT, nodes: DRAFT.nodes.slice(1) }], executions: [RUN] }, /other nodes/],
  [
    "holds one node more",
    { workflows: [{ ...DRAFT, nodes: [...DRAFT.nodes, { name: "Call", type: "n8n-nodes-base.httpRequest" }] }], executions: [RUN] },
    /other nodes/,
  ],
  ["never ran", { workflows: [DRAFT], executions: [] }, /did not run once and well/],
  ["failed to run", { workflows: [DRAFT], executions: [{ ...RUN, status: "error" }] }, /did not run once and well/],
  ["ran without the test data", { workflows: [DRAFT], executions: [{ ...RUN, data: '["Hello "]' }] }, /did not greet/],
];

for (const [label, state, message] of FAULTS) {
  test(`a workflow that ${label} fails the check`, async (t) => {
    const { signIn } = await n8nOf(t, state);
    await assert.rejects(check(await signIn(PASSWORD), NAME), message);
  });
}

test("every workflow of this test goes, also one of an older run, and no other", async (t) => {
  const left = { ...DRAFT, id: "w4", name: "small-r0", isArchived: true };
  const state = { workflows: [OTHERS, DRAFT, left], executions: [RUN] };
  const { signIn } = await n8nOf(t, state);
  await remove(await signIn(PASSWORD), PREFIX);
  assert.deepEqual(state.workflows, [OTHERS]);
});

test("a removal that fails does not hide why the check failed", async (t) => {
  const state = { workflows: [{ ...DRAFT, active: true }], executions: [RUN] };
  const { signIn } = await n8nOf(t, state);
  const n8n = await signIn(PASSWORD);
  const withoutRemoval = async (method, route, body) => {
    if (method === "DELETE") throw new Error("the removal was refused");
    return n8n(method, route, body);
  };
  await assert.rejects(checkAndRemove(withoutRemoval, PREFIX, NAME), (error) => {
    assert.match(error.message, /no draft/);
    assert.match(error.message, /the removal was refused/);
    return true;
  });
});

test("the workflow goes after a good check, too", async (t) => {
  const state = { workflows: [OTHERS, DRAFT], executions: [RUN] };
  const { signIn } = await n8nOf(t, state);
  await checkAndRemove(await signIn(PASSWORD), PREFIX, NAME);
  assert.deepEqual(state.workflows, [OTHERS]);
});

test("a refused sign-in fails without naming the password", async (t) => {
  const { signIn } = await n8nOf(t, { workflows: [], executions: [] });
  await assert.rejects(signIn("another-password"), (error) => {
    assert.match(error.message, /\/login answered 401/);
    assert.doesNotMatch(error.message, /another-password/);
    return true;
  });
});
