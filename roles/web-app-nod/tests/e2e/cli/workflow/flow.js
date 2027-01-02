const { randomUUID } = require("node:crypto");
const { once } = require("node:events");
const { readFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");

const { startModel } = require("./model.js");

const DEADLINE_MS = 240_000;
const END_MS = 60_000;
const REQUEST_MS = 30_000;
const POLL_MS = 1_000;
const BUILD_TOOL = "mcp__n8n__create_workflow_from_code";
const RUN_TOOL = "mcp__n8n__test_workflow";
const WORKING = ["queued", "running"];
const UNSETTLED = [...WORKING, "waiting"];

/**
 * @param {string} prefix of every workflow this test builds.
 * @param {string} run a word no other run uses.
 * @param {string} draft code of the workflow for the tool of n8n.
 * Returns: what the stand-in answers, see nextStep in model.js.
 */
function planOf(prefix, run, draft) {
  const name = `${prefix}${run}`;
  const opening = `Build a small workflow named ${prefix}`;
  return {
    run,
    opening,
    request: `${opening}${run} in my n8n: a manual trigger and one Set node that greets the name it gets. Leave it as a draft and run it once with test data.`,
    reply: `The draft ${name} is in n8n and ran once with test data.`,
    steps: [
      { tool: BUILD_TOOL, input: () => ({ name, code: draft }) },
      {
        tool: RUN_TOOL,
        input: ([built]) => {
          const [, workflowId] = /"workflowId":\s*"([^"]+)"/.exec(built) || [];
          if (!workflowId) throw new Error(`n8n did not build the workflow: ${built}`);
          return { workflowId, pinData: { Start: [{ json: { name } }] } };
        },
      },
    ],
  };
}

/**
 * @param {{port: string, publicUrl: string, token: string}} access of the Nod server on its loopback.
 * Returns: a caller of its API, which throws on every status but 200.
 */
function clientOf({ port, publicUrl, token }) {
  const { host } = new URL(publicUrl);
  return async (method, route, body) => {
    const request = http.request({
      host: "127.0.0.1",
      port,
      method,
      path: route,
      headers: { host, authorization: `Bearer ${token}`, ...(body && { "content-type": "application/json" }) },
      signal: AbortSignal.timeout(REQUEST_MS),
    });
    request.end(body && JSON.stringify(body));
    const [response] = await once(request, "response");
    const text = Buffer.concat(await response.toArray()).toString();
    if (response.statusCode !== 200) throw new Error(`${method} ${route} answered ${response.statusCode}: ${text}`);
    return JSON.parse(text);
  };
}

function standInsOf({ connections }, model) {
  return connections.filter(({ models }) => models.some(({ id }) => id === model));
}

async function removeStandIns(nod, model) {
  for (const { id } of standInsOf(await nod("GET", "/api/models"), model)) {
    await nod("DELETE", `/api/models/connections/${id}`);
  }
}

async function useStandIn(nod, { model, url }) {
  const [{ id: connectionId, models }] = standInsOf(await nod("POST", "/api/models/endpoints", { url }), model);
  const { efforts } = models.find(({ id }) => id === model);
  await nod("PUT", "/api/models/selection", { connectionId, modelId: model, effort: efforts[0] });
  await nod("PUT", "/api/models/backups", { backups: [] });
}

/**
 * @param {(function(): Promise<void>)[]} steps to run in their order, each also after a failure.
 * Returns: nothing; throws with every reason once the last step is through.
 */
async function runAll(steps) {
  const reasons = [];
  for (const step of steps) {
    try {
      await step();
    } catch (error) {
      reasons.push(error.message);
    }
  }
  if (reasons.length) throw new Error(reasons.join("\n"));
}

function holdsOpenTask({ tasks }) {
  return tasks.some(({ closedAt }) => closedAt === null);
}

async function requireIdle(nod) {
  const state = await nod("GET", "/api/state");
  const { turns, messages, pendingAnswerChoiceMessageIds } = state;
  const asks = pendingAnswerChoiceMessageIds.length > 0 || messages.some(({ approval }) => approval?.state === "pending");
  if (asks || holdsOpenTask(state) || turns.some(({ status }) => WORKING.includes(status))) {
    throw new Error(
      "Nod is not idle: it works on something, holds an open task or waits for an answer; let it finish or stop it in Nod",
    );
  }
}

/**
 * @param {function(string, string, object=): Promise<object>} nod see clientOf.
 * @param {string} model name of the stand-in.
 * Returns: the {selection, backups} to give back after the test; throws when Nod
 *   would refuse to take them back.
 */
async function modelsToRestore(nod, model) {
  const state = await nod("GET", "/api/models");
  const { connections, selection, backups } = state;
  const left = standInsOf(state, model);
  const usable = connections.filter((connection) => connection.status === "connected" && !left.includes(connection));
  const offered = (choice) =>
    usable
      .filter(({ id }) => id === choice?.connectionId)
      .flatMap(({ models }) => models)
      .some(({ id, efforts }) => id === choice.modelId && efforts.includes(choice.effort));
  if (![selection, ...backups].every(offered)) {
    throw new Error(
      "Nod could not get its model and its backup models back after the test, as each needs a connected server that still offers the model with its effort; a killed run of this test loses them, so select them in Nod",
    );
  }
  return { selection, backups };
}

/**
 * @param {function(string, string, object=): Promise<object>} nod see clientOf.
 * @param {{retire: function(): void}} standIn see startModel, which answers the turn no more from here on.
 * @param {string} turnId the turn of this test.
 * @param {number} endMs how long a turn that must not be stopped may take to end without its model.
 * Returns: nothing; the turn is over and builds nothing any more. Nod can only
 *   stop all of its work at once, so a turn beside other work ends by itself;
 *   throws when it does not.
 */
async function endTurn(nod, standIn, turnId, endMs) {
  standIn.retire();
  const patience = AbortSignal.timeout(endMs);
  for (;;) {
    const state = await nod("GET", "/api/state");
    const { turns } = state;
    if (!UNSETTLED.includes(turns.find(({ id }) => id === turnId).status)) return;
    const others = turns.some(({ id, status }) => id !== turnId && WORKING.includes(status));
    if (!others && !holdsOpenTask(state)) {
      await nod("POST", "/api/thread/stop", {});
      return;
    }
    if (patience.aborted) {
      throw new Error("the turn of this test stays open in Nod, because a stop would end other work, too; stop it in Nod");
    }
    await delay(POLL_MS);
  }
}

async function hasReplied(nod, turnId, reply) {
  const { turns, messages } = await nod("GET", "/api/state");
  const { status, error } = turns.find(({ id }) => id === turnId);
  if (WORKING.includes(status)) return false;
  if (status !== "succeeded") throw new Error(`the turn of Nod ended as ${status}: ${error}`);
  const { text } = messages.filter((message) => message.turnId === turnId).at(-1);
  if (text !== reply) throw new Error(`Nod closed with other words: ${text}`);
  return true;
}

async function converse(nod, standIn, { request, reply }, { signal, endMs }) {
  const { unknown } = standIn;
  const { threadId } = await nod("GET", "/api/state");
  const { turnId } = await nod("POST", "/api/messages", { text: request, threadId, clientMessageId: randomUUID() });
  let replied = false;
  await runAll([
    async () => {
      for (; !replied; replied = await hasReplied(nod, turnId, reply)) {
        if (unknown.length) throw new Error("the stand-in refused a question of Nod");
        if (signal.aborted) throw new Error("Nod did not end its turn in time");
        await delay(POLL_MS);
      }
    },
    async () => replied || endTurn(nod, standIn, turnId, endMs),
  ]);
}

/**
 * @param {function(string, string, object=): Promise<object>} nod see clientOf.
 * @param {object} plan see planOf.
 * @param {{signal: AbortSignal, endMs: number}} patience signal ends the wait for the reply of Nod, for endMs see endTurn.
 * Returns: nothing; Nod built and ran the workflow, and its models are as before.
 */
async function buildWithNod(nod, plan, patience) {
  const standIn = await startModel(plan);
  const { model, unknown } = standIn;
  try {
    await requireIdle(nod);
    const { selection, backups } = await modelsToRestore(nod, model);
    await removeStandIns(nod, model);
    await runAll([
      async () => {
        await useStandIn(nod, standIn);
        await converse(nod, standIn, plan, patience);
      },
      () => nod("PUT", "/api/models/backups", { backups }),
      () => nod("PUT", "/api/models/selection", selection),
      () => removeStandIns(nod, model),
      async () => {
        if (unknown.length) throw new Error(`refused questions:\n${unknown.join("\n\n")}`);
      },
    ]);
  } finally {
    await standIn.close();
  }
}

async function main([prefix, run]) {
  const { NOD_AUTH_TOKEN, NOD_PUBLIC_URL, PORT } = process.env;
  await buildWithNod(
    clientOf({ port: PORT, publicUrl: NOD_PUBLIC_URL, token: NOD_AUTH_TOKEN }),
    planOf(prefix, run, readFileSync(path.join(__dirname, "draft.ts"), "utf8")),
    { signal: AbortSignal.timeout(DEADLINE_MS), endMs: END_MS },
  );
}

if (require.main === module) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}

module.exports = { buildWithNod, clientOf, planOf };
