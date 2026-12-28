const http = require("node:http");

const SENTENCE = "The mock model answers every question with this one sentence, so a test knows each word of the draft in advance.";

function resolve(schema, root) {
  if (schema.$ref) {
    return resolve(schema.$ref.split("/").slice(1).reduce((node, key) => node[key], root), root);
  }
  const choice = schema.anyOf || schema.oneOf;
  return choice ? resolve(choice[0], root) : schema;
}

function valueFor(node, root) {
  const schema = resolve(node, root);
  if (schema.enum) return schema.enum[0];
  if ("const" in schema) return schema.const;
  if (schema.properties) {
    return Object.fromEntries(Object.entries(schema.properties).map(([name, property]) => [name, valueFor(property, root)]));
  }
  if (schema.type === "array") {
    const length = "minItems" in schema ? Math.max(schema.minItems, 1) : 1;
    return Array.from({ length }, () => valueFor(schema.items, root));
  }
  if (schema.type === "integer" || schema.type === "number") return "minimum" in schema ? schema.minimum : 0;
  if (schema.type === "boolean") return true;
  return SENTENCE.slice(0, schema.maxLength);
}

function answer(body) {
  const format = body.response_format;
  if (!format || !format.json_schema) return SENTENCE;
  return JSON.stringify(valueFor(format.json_schema.schema, format.json_schema.schema));
}

function events(body) {
  const chunk = { id: "chatcmpl-mock", object: "chat.completion.chunk", created: 0, model: body.model };
  return [
    { ...chunk, choices: [{ index: 0, delta: { role: "assistant", content: answer(body) }, finish_reason: null }] },
    { ...chunk, choices: [{ index: 0, delta: {}, finish_reason: "stop" }] },
  ];
}

function completion(body) {
  return {
    id: "chatcmpl-mock",
    object: "chat.completion",
    created: 0,
    model: body.model,
    choices: [{ index: 0, message: { role: "assistant", content: answer(body) }, finish_reason: "stop" }],
    usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 },
  };
}

function handle(request, response) {
  if (request.method === "GET" && request.url === "/health") {
    response.end("ok");
    return;
  }
  if (request.method !== "POST" || request.url !== "/v1/chat/completions") {
    response.writeHead(404).end();
    return;
  }
  const parts = [];
  request.on("data", (part) => parts.push(part));
  request.on("end", () => {
    const body = JSON.parse(Buffer.concat(parts).toString("utf8"));
    if (body.stream) {
      response.writeHead(200, { "Content-Type": "text/event-stream" });
      response.end(`${events(body).map((event) => `data: ${JSON.stringify(event)}\n\n`).join("")}data: [DONE]\n\n`);
      return;
    }
    response.writeHead(200, { "Content-Type": "application/json" });
    response.end(JSON.stringify(completion(body)));
  });
}

module.exports = { SENTENCE, answer, handle };

if (require.main === module) http.createServer(handle).listen(Number(process.env.MOCK_PORT), "0.0.0.0");
