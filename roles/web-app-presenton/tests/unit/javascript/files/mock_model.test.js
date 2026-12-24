const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const path = require("node:path");

const mock = require(path.resolve(__dirname, "../../../../files/javascript/mock_model.js"));

const OUTLINE = {
  $defs: { Slide: { type: "object", properties: { content: { type: "string", maxLength: 20 }, page: { type: "integer", minimum: 3 } } } },
  type: "object",
  properties: {
    slides: { type: "array", minItems: 2, items: { $ref: "#/$defs/Slide" } },
    tone: { enum: ["calm", "loud"] },
    kind: { const: "draft" },
    note: { anyOf: [{ type: "string" }, { type: "null" }] },
    final: { type: "boolean" },
  },
};

function format(schema) {
  return { type: "json_schema", json_schema: { name: "response", schema } };
}

async function ask(url, options) {
  const server = http.createServer(mock.handle);
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const response = await fetch(`http://127.0.0.1:${server.address().port}${url}`, options);
    return { status: response.status, type: response.headers.get("content-type"), text: await response.text() };
  } finally {
    server.closeAllConnections();
    await new Promise((resolve) => server.close(resolve));
  }
}

test("an answer has the shape the request asks for", () => {
  const slide = { content: mock.SENTENCE.slice(0, 20), page: 3 };
  assert.deepEqual(JSON.parse(mock.answer({ response_format: format(OUTLINE) })), {
    slides: [slide, slide],
    tone: "calm",
    kind: "draft",
    note: mock.SENTENCE,
    final: true,
  });
});

test("a request without a schema gets the plain sentence", () => {
  assert.equal(mock.answer({}), mock.SENTENCE);
});

test("a streamed answer carries the whole text and ends with [DONE]", async () => {
  const body = JSON.stringify({ model: "mock", stream: true });
  const { status, type, text } = await ask("/v1/chat/completions", { method: "POST", body });
  assert.equal(status, 200);
  assert.equal(type, "text/event-stream");
  const data = text.trim().split("\n\n").map((line) => line.slice("data: ".length));
  assert.equal(data.pop(), "[DONE]");
  const choices = data.map((entry) => JSON.parse(entry).choices[0]);
  assert.equal(choices.map((choice) => choice.delta.content || "").join(""), mock.SENTENCE);
  assert.equal(choices.at(-1).finish_reason, "stop");
});

test("an answer in one piece names the model that was asked", async () => {
  const body = JSON.stringify({ model: "mock" });
  const { text } = await ask("/v1/chat/completions", { method: "POST", body });
  const reply = JSON.parse(text);
  assert.equal(reply.model, "mock");
  assert.equal(reply.choices[0].message.content, mock.SENTENCE);
});

test("only the health and the chat route exist", async () => {
  assert.equal((await ask("/health")).status, 200);
  assert.equal((await ask("/v1/models")).status, 404);
  assert.equal((await ask("/v1/chat/completions")).status, 404);
});
