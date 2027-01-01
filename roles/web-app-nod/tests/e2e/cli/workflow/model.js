const http = require("node:http");

const MODEL = "infinito-e2e-model";
const CONTEXT_TOKENS = 262_144;
const LOADER = "nod_tool_search";
const MAIN_OPENING = "You are Nod. Complete currentInstruction.";
const SERVER_PROBES = ["/api/version", "/api/v1/models"];
const APP_CALL = "CONNECTED_MCP_CALL";
const QUOTED = 1_000;

/**
 * @param {string | {type: string, text?: string}[]} content of one chat message.
 * Returns: its text.
 */
function textOf(content) {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) return content.map((part) => part.text).join("\n");
  return "";
}

function instructionsOf(messages) {
  return messages
    .filter(({ role }) => role === "system" || role === "developer")
    .map(({ content }) => textOf(content))
    .join("\n");
}

function questionOf(messages) {
  return messages
    .filter(({ role }) => role === "user")
    .map(({ content }) => textOf(content))
    .join("\n");
}

function resultOf(messages, id) {
  const answer = messages.find(({ role, tool_call_id }) => role === "tool" && tool_call_id === id);
  return answer && textOf(answer.content);
}

/**
 * @param {{action: {name: string, arguments: {tool: string, account: {name: string}}},
 *   userMessages: {source: string, text: string}[]}} input the question of Nod whether one action may run.
 * @param {{request: string, steps: {tool: string}[]}} plan see nextStep.
 * Returns: the approval, bound to the message of the test.
 */
function approve({ action, userMessages }, { request, steps }) {
  const asked = userMessages.find(({ text }) => text === request);
  const tool = action.name === APP_CALL && `mcp__${action.arguments.account.name}__${action.arguments.tool}`;
  if (!asked || !steps.some((step) => step.tool === tool)) {
    throw new Error(`may ${tool || action.name} run, which the test did not ask for?`);
  }
  return { run: true, source: asked.source };
}

class OwnersWords extends Error {}

/**
 * @param {string[]} texts messages a question of Nod is about.
 * @param {{opening: string}} plan see nextStep.
 * @param {object} reply the answer when this test wrote all of them.
 * Returns: that answer; throws OwnersWords when somebody else wrote one of them.
 */
function aboutTest(texts, { opening }, reply) {
  if (!texts.every((text) => text.startsWith(opening))) throw new OwnersWords("a question about words of the owner");
  return reply;
}

const SIDE_QUESTIONS = [
  { opening: 'Return only {"ok":true}.', answer: () => ({ ok: true }) },
  { opening: "You decide whether an AI assistant may run one action for its user now.", answer: approve },
  {
    opening: "Decide whether one proposed connected-app action only reads existing information",
    answer: () => ({ readOnly: false }),
  },
  {
    opening: "You read one message a user sent in reply to an assistant's yes or no question",
    answer: ({ reply }, plan) => aboutTest([reply], plan, { answer: "other" }),
  },
  {
    opening: "Write the short line Nod shows while it starts on the owner's message.",
    answer: ({ message }, plan) => aboutTest([message], plan, { line: "" }),
  },
  {
    opening: "You maintain long-term memory for a personal assistant.",
    answer: ({ messages }, plan) => aboutTest(messages.map(({ text }) => text), plan, { ops: [] }),
  },
];

/**
 * @param {object[]} messages the conversation as Nod sends it.
 * @param {string[]} declared names of the tools Nod offers with this question.
 * @param {{run: string, opening: string, request: string, reply: string,
 *   steps: {tool: string, input: function(string[]): object}[]}} plan
 *   a word no other run uses, the first words every run of the test writes to Nod,
 *   the message of this run, the closing words and the tools to call in their
 *   order; input receives the results of the steps before.
 * Returns: the next tool call or the closing words.
 */
function nextStep(messages, declared, { run, request, reply, steps }) {
  if (!questionOf(messages).includes(request)) {
    throw new Error("a conversation the test did not start");
  }
  const results = steps
    .map((_, index) => resultOf(messages, `call_${run}_step_${index}`))
    .filter((result) => result !== undefined);
  const next = results.length;
  if (next === steps.length) return { text: reply };
  const { tool, input } = steps[next];
  if (declared.includes(tool)) {
    return { call: { id: `call_${run}_step_${next}`, name: tool, arguments: input(results) } };
  }
  const id = `call_${run}_search_${next}`;
  if (resultOf(messages, id) !== undefined || !declared.includes(LOADER)) {
    throw new Error(`${tool} is not offered, only ${declared.join(", ")}`);
  }
  return { call: { id, name: LOADER, arguments: { query: tool } } };
}

function replyTo({ messages, stream, tools }, plan) {
  if (stream !== true) throw new Error("an answer that is not streamed");
  const instructions = instructionsOf(messages);
  if (instructions.startsWith(MAIN_OPENING)) {
    return nextStep(messages, (tools || []).map((tool) => tool.function.name), plan);
  }
  const side = SIDE_QUESTIONS.find(({ opening }) => instructions.startsWith(opening));
  if (!side) throw new Error("a question the stand-in does not know");
  return { text: JSON.stringify(side.answer(JSON.parse(questionOf(messages)), plan)) };
}

/**
 * @param {{messages: object[], tools?: {function: {name: string}}[], stream: boolean}} body one chat completion request.
 * @param {object} plan see nextStep.
 * Returns: {text} or {call}; throws with the instructions of a question it does
 *   not know, without its input, which can hold words of the owner.
 */
function answer(body, plan) {
  try {
    return replyTo(body, plan);
  } catch (error) {
    const instructions = instructionsOf(body.messages).slice(0, QUOTED);
    throw new Error(`${error.message}\n${instructions}`, { cause: error });
  }
}

function deltasOf({ text, call }) {
  if (text !== undefined) return [{ role: "assistant", content: text }];
  const { id, name } = call;
  return [
    { role: "assistant", content: null, tool_calls: [{ index: 0, id, type: "function", function: { name, arguments: "" } }] },
    { tool_calls: [{ index: 0, function: { arguments: JSON.stringify(call.arguments) } }] },
  ];
}

function send(response, reply) {
  const event = (fields) =>
    `data: ${JSON.stringify({ id: "chatcmpl-e2e", object: "chat.completion.chunk", created: 0, model: MODEL, ...fields })}\n\n`;
  const choice = (delta, finish_reason) => event({ choices: [{ index: 0, delta, finish_reason }] });
  response.writeHead(200, { "content-type": "text/event-stream" });
  for (const delta of deltasOf(reply)) response.write(choice(delta, null));
  response.write(choice({}, reply.call ? "tool_calls" : "stop"));
  response.write(event({ choices: [], usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 } }));
  response.end("data: [DONE]\n\n");
}

function json(response, status, value) {
  response.writeHead(status, { "content-type": "application/json" });
  response.end(JSON.stringify(value));
}

async function bodyOf(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  return Buffer.concat(chunks).toString();
}

/**
 * @param {object} plan see nextStep.
 * Returns: the running stand-in on a loopback port: {model, url, unknown, retire(), close()};
 * unknown lists every question it refused, except those about words of the owner,
 * which Nod asks again later; after retire it refuses every question and lists none.
 */
async function startModel(plan) {
  const unknown = [];
  let retired = false;
  const server = http.createServer(async (request, response) => {
    const route = `${request.method} ${request.url}`;
    if (route === "GET /v1/models") {
      return json(response, 200, {
        object: "list",
        data: [{ id: MODEL, object: "model", context_length: CONTEXT_TOKENS }],
      });
    }
    if (request.method === "GET" && SERVER_PROBES.includes(request.url)) return json(response, 404, {});
    try {
      const body = await bodyOf(request);
      if (retired) return json(response, 400, { error: { message: "the test is over" } });
      if (route !== "POST /v1/chat/completions") throw new Error(`a path the stand-in does not serve: ${route}`);
      return send(response, answer(JSON.parse(body), plan));
    } catch (error) {
      if (!(error.cause instanceof OwnersWords)) unknown.push(error.message);
      return json(response, 400, { error: { message: error.message } });
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return {
    model: MODEL,
    url: `http://127.0.0.1:${server.address().port}/v1`,
    unknown,
    retire: () => {
      retired = true;
    },
    close: () =>
      new Promise((resolve) => {
        server.close(resolve);
        server.closeAllConnections();
      }),
  };
}

module.exports = { answer, startModel };
