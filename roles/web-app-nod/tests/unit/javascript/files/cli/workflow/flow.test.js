const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");

const { serve } = require("./_server");
const { buildWithNod, clientOf, planOf } = require(
  path.resolve(__dirname, "../../../../../e2e/cli/workflow/flow.js"),
);

const TOKEN = "t".repeat(48);
const HOST = "nod.example.test";
const DRAFT = "the code of the draft";
const PREFIX = "small-";
const PLAN = planOf(PREFIX, "r1", DRAFT);
const OFFERED = [
  { id: "platform", efforts: ["low"] },
  { id: "spare", efforts: ["off", "low"] },
];
const GATEWAY = {
  connections: [{ id: "gateway", status: "connected", models: OFFERED }],
  selection: { connectionId: "gateway", modelId: "platform", effort: "low" },
  backups: [{ connectionId: "gateway", modelId: "spare", effort: "low" }],
};

async function ask(url, messages, tools) {
  const response = await fetch(`${url}/chat/completions`, {
    method: "POST",
    body: JSON.stringify({ messages, stream: true, tools: tools.map((name) => ({ function: { name } })) }),
  });
  const text = await response.text();
  if (response.status !== 200) return { failed: true };
  const deltas = text
    .split("\n\n")
    .filter((event) => event.startsWith("data: {"))
    .flatMap((event) => JSON.parse(event.replace("data: ", "")).choices.map(({ delta }) => delta));
  const calls = deltas.flatMap(({ tool_calls }) => tool_calls || []);
  if (!calls.length) return { text: deltas.map(({ content }) => content || "").join("") };
  return { id: calls[0].id, name: calls[0].function.name, input: JSON.parse(calls[1].function.arguments) };
}

class Nod {
  /**
   * @param {function(string, object): (string | undefined | Promise<string>)} n8n answers one tool call, undefined never.
   * @param {object[]} extra side question asked before the message, or none.
   */
  constructor(n8n, extra) {
    Object.assign(this, structuredClone(GATEWAY), { n8n, extra, turn: { id: "older", status: "succeeded" }, used: [], stopped: false });
    Object.assign(this, { tasks: [], choices: [], approval: null });
  }

  view() {
    const { connections, selection, backups } = this;
    return { connections, selection, backups };
  }

  async converse(text) {
    const { url } = this.connections.find(({ id }) => id === this.selection.connectionId);
    const messages = [
      { role: "system", content: "You are Nod. Complete currentInstruction." },
      { role: "user", content: text },
    ];
    const tools = ["nod_tool_search"];
    if (this.extra.length) await ask(url, this.extra, []);
    for (;;) {
      const { failed, text: closing, id, name, input } = await ask(url, messages, tools);
      if (failed) return this.end("failed", "the model refused");
      if (closing) return this.end("succeeded", closing);
      if (name === "nod_tool_search") tools.push(input.query);
      this.used.push(name);
      const content = name === "nod_tool_search" ? "loaded" : await this.n8n(name, input);
      if (content === undefined) return undefined;
      messages.push({ role: "tool", tool_call_id: id, content });
    }
  }

  end(status, text) {
    Object.assign(this.turn, { status, error: text, text });
  }

  async connect(url) {
    const { data } = await (await fetch(`${url}/models`)).json();
    this.connections.push({ id: "stand-in", status: "connected", url, models: data.map(({ id }) => ({ id, efforts: ["off"] })) });
  }

  disconnect(id) {
    this.connections = this.connections.filter((connection) => connection.id !== id);
    if (this.selection.connectionId === id) this.selection = null;
  }

  state() {
    const { id, status, error, text } = this.turn;
    const { tasks, choices: pendingAnswerChoiceMessageIds, approval } = this;
    const messages = [{ turnId: "older", text: "earlier", approval }, { turnId: id, text, approval: null }];
    return { threadId: "thread", tasks, pendingAnswerChoiceMessageIds, messages, turns: [{ id, status, error }] };
  }

  hear(text) {
    this.turn = { id: "turn", status: "running" };
    this.converse(text);
    return { turnId: "turn" };
  }
}

const ROUTES = new Map([
  ["GET /api/models", () => undefined],
  ["POST /api/models/endpoints", (nod, { url }) => nod.connect(url)],
  ["PUT /api/models/selection", (nod, selection) => Object.assign(nod, { selection }) && undefined],
  ["PUT /api/models/backups", (nod, { backups }) => Object.assign(nod, { backups }) && undefined],
  ["DELETE /api/models/connections", (nod, _, id) => nod.disconnect(id)],
  ["GET /api/state", (nod) => nod.state()],
  ["POST /api/messages", (nod, { text }) => nod.hear(text)],
  ["POST /api/thread/stop", (nod) => Object.assign(nod, { stopped: true }) && undefined],
]);

/**
 * @param {object} t test context, which stops the server again.
 * @param {Nod} nod state behind the API.
 * Returns: a caller of that API.
 */
async function apiOf(t, nod) {
  const port = await serve(t, async (request, body, response) => {
    const admitted = request.headers.host === HOST && request.headers.authorization === `Bearer ${TOKEN}`;
    const [route, id] = `${request.method} ${request.url}`.split(/(?<=connections)\//);
    const answer = ROUTES.get(route);
    const known = typeof answer === "function";
    response.statusCode = !admitted ? 403 : known ? 200 : 404;
    response.end(JSON.stringify(admitted && known ? (await answer(nod, body && JSON.parse(body), id)) || nod.view() : {}));
  });
  return clientOf({ port, publicUrl: `https://${HOST}`, token: TOKEN });
}

const n8nThatWorks = (calls) => (name, input) => {
  calls.push([name, input]);
  return name.endsWith("test_workflow") ? '{"executionId":"1","status":"success"}' : '{"workflowId":"w7","nodeCount":2}';
};

const PATIENT = () => ({ signal: AbortSignal.timeout(30_000), endMs: 30_000 });
const HASTY = () => ({ signal: AbortSignal.timeout(1_500), endMs: 1_500 });
const ERRAND = { id: "errand", closedAt: null };

test("Nod is led to build the draft and to run it with test data", async (t) => {
  const calls = [];
  const nod = new Nod(n8nThatWorks(calls), []);
  await buildWithNod(await apiOf(t, nod), PLAN, PATIENT());
  assert.deepEqual(calls, [
    ["mcp__n8n__create_workflow_from_code", { name: "small-r1", code: DRAFT }],
    ["mcp__n8n__test_workflow", { workflowId: "w7", pinData: { Start: [{ json: { name: "small-r1" } }] } }],
  ]);
  assert.deepEqual([nod.view(), nod.stopped], [GATEWAY, false]);
});

const FAILURES = [
  ["n8n refuses the draft", () => "the code does not parse", [], PATIENT, /the code does not parse/, false],
  ["Nod asks something unknown", n8nThatWorks([]), [{ role: "system", content: "Pick a colour." }], PATIENT, /Pick a colour\./, false],
  ["Nod never ends", () => undefined, [], HASTY, /in time/, true],
];

for (const [label, n8n, extra, patience, message, stopped] of FAILURES) {
  test(`the models of Nod are as before and only an open turn is stopped when ${label}`, async (t) => {
    const nod = new Nod(n8n, extra);
    await assert.rejects(buildWithNod(await apiOf(t, nod), PLAN, patience()), message);
    assert.deepEqual([nod.view(), nod.stopped], [GATEWAY, stopped]);
  });
}

test("a clean-up step that fails hides neither the first reason nor the steps after it", async (t) => {
  const nod = new Nod(() => "the code does not parse", []);
  const api = await apiOf(t, nod);
  const withoutRemoval = async (method, route, body) => {
    if (method === "DELETE") throw new Error("the removal was refused");
    return api(method, route, body);
  };
  await assert.rejects(buildWithNod(withoutRemoval, PLAN, PATIENT()), (error) => {
    assert.match(error.message, /the removal was refused/);
    assert.match(error.message, /the code does not parse/);
    return true;
  });
  const { selection, backups } = GATEWAY;
  assert.deepEqual([nod.selection, nod.backups], [selection, backups]);
});

test("the turn of the test stays open when a stop would end a task of the owner, too", async (t) => {
  const nod = new Nod(() => {
    nod.tasks = [ERRAND];
  }, []);
  await assert.rejects(buildWithNod(await apiOf(t, nod), PLAN, HASTY()), /stays open in Nod/);
  assert.deepEqual([nod.view(), nod.stopped], [GATEWAY, false]);
});

test("a turn that must not be stopped has ended before the test gives up, so nothing is built after the clean-up", async (t) => {
  const calls = [];
  const nod = new Nod(async (name, input) => {
    nod.tasks = [ERRAND];
    await delay(4_000);
    return n8nThatWorks(calls)(name, input);
  }, []);
  const { signal } = HASTY();
  await assert.rejects(buildWithNod(await apiOf(t, nod), PLAN, { ...PATIENT(), signal }), (error) => {
    assert.match(error.message, /in time/);
    assert.doesNotMatch(error.message, /stays open|refused questions/);
    return true;
  });
  assert.deepEqual([nod.turn.status, calls.length, nod.view(), nod.stopped], ["failed", 1, GATEWAY, false]);
});

test("a question the owner has answered and a finished task do not keep the test away", async (t) => {
  const settled = {
    turn: { id: "older", status: "waiting" },
    approval: { state: "approved" },
    tasks: [{ id: "errand", closedAt: "2026-12-24T12:00:00Z" }],
  };
  const nod = Object.assign(new Nod(n8nThatWorks([]), []), settled);
  await buildWithNod(await apiOf(t, nod), PLAN, PATIENT());
  assert.deepEqual([nod.view(), nod.stopped], [GATEWAY, false]);
});

test("a stand-in that a killed run left behind is removed first", async (t) => {
  const nod = new Nod(n8nThatWorks([]), []);
  const api = await apiOf(t, nod);
  nod.connections.push(LEFT);
  await buildWithNod(api, PLAN, PATIENT());
  assert.deepEqual(nod.view(), GATEWAY);
});

const LEFT = { id: "left", status: "connected", models: [{ id: "infinito-e2e-model", efforts: ["off"] }] };
const UNREADY = [
  ["has no model selected", { selection: null }, /select them in Nod/],
  [
    "lost its model to a killed run",
    { connections: [LEFT], selection: { connectionId: "left", modelId: "infinito-e2e-model", effort: "off" } },
    /select them in Nod/,
  ],
  [
    "could not get its model back",
    { connections: [{ ...GATEWAY.connections[0], status: "disconnected" }] },
    /select them in Nod/,
  ],
  [
    "could not get a backup model back",
    { backups: [{ connectionId: "gone", modelId: "spare", effort: "low" }] },
    /select them in Nod/,
  ],
  ["is offered its model no longer", { selection: { ...GATEWAY.selection, modelId: "gone" } }, /select them in Nod/],
  ["is offered the effort of its model no longer", { selection: { ...GATEWAY.selection, effort: "off" } }, /select them in Nod/],
  ["is offered a backup model no longer", { backups: [...GATEWAY.backups, { ...GATEWAY.backups[0], modelId: "gone" }] }, /select them in Nod/],
  ["is offered the effort of a backup model no longer", { backups: [{ ...GATEWAY.backups[0], effort: "high" }] }, /select them in Nod/],
  ["works on something else", { turn: { id: "older", status: "running" } }, /not idle/],
  ["holds an open task of its owner", { tasks: [ERRAND] }, /not idle/],
  ["waits for a yes or no of its owner", { approval: { state: "pending" } }, /not idle/],
  ["waits for a choice of its owner", { choices: ["question"] }, /not idle/],
];

for (const [label, state, message] of UNREADY) {
  test(`a Nod that ${label} is left as it is`, async (t) => {
    const nod = Object.assign(new Nod(n8nThatWorks([]), []), state);
    const before = structuredClone(nod.view());
    await assert.rejects(buildWithNod(await apiOf(t, nod), PLAN, PATIENT()), message);
    assert.deepEqual([nod.view(), nod.used, nod.stopped], [before, [], false]);
  });
}

test("no turn is stopped when the message of the test never reached Nod", async (t) => {
  const nod = new Nod(n8nThatWorks([]), []);
  const api = await apiOf(t, nod);
  const withoutMessage = async (method, route, body) => {
    if (route === "/api/messages") throw new Error("the message was refused");
    return api(method, route, body);
  };
  await assert.rejects(buildWithNod(withoutMessage, PLAN, PATIENT()), /the message was refused/);
  assert.deepEqual([nod.view(), nod.stopped], [GATEWAY, false]);
});
