const test = require("node:test");
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const { serve } = require("./cli/workflow/_server");

const SCRIPT = pathToFileURL(path.resolve(__dirname, "../../../../files/javascript/await_gateway.mjs"));
const KEY = "k".repeat(24);
const OK = 200;
const ASLEEP = 503;
const BROKEN = null;

/**
 * @param {object} t test context, which gives the old settings back.
 * @param {object} env settings of Nod.
 * Returns: what the script reported, once it lets Nod start.
 */
async function letStart(t, env) {
  const { env: before } = process;
  t.after(() => Object.assign(process, { env: before }));
  Object.assign(process, { env });
  const { mock } = t.mock.method(console, "error", () => {});
  await import(`${SCRIPT}?${randomUUID()}`);
  return mock.calls.map((call) => call.arguments.join(" "));
}

/**
 * @param {object} t test context.
 * @param {number[]} answers HTTP status of each answer in turn, BROKEN cuts the line; the last one repeats.
 * Returns: {env, requests} for a gateway that answers so.
 */
async function gateway(t, answers) {
  const requests = [];
  const port = await serve(t, async ({ url, headers }, _body, response) => {
    const status = answers[Math.min(requests.length, answers.length - 1)];
    requests.push(`${url} ${headers.authorization} ${headers.connection}`);
    if (status === BROKEN) response.destroy();
    else response.writeHead(status).end("{}");
  });
  return {
    requests,
    env: {
      OPENAI_COMPATIBLE_BASE_URL: `http://127.0.0.1:${port}/v1`,
      OPENAI_COMPATIBLE_API_KEY: KEY,
      NOD_GATEWAY_WAIT_SECONDS: "30",
    },
  };
}

test("Nod starts once a gateway that woke up late lists its models, and inherits no open connection", async (t) => {
  const { env, requests } = await gateway(t, [BROKEN, ASLEEP, OK]);
  assert.deepEqual(await letStart(t, env), []);
  assert.deepEqual(requests, Array(3).fill(`/v1/models Bearer ${KEY} close`));
});

test("Nod starts without a model when the gateway stays away", async (t) => {
  const { env, requests } = await gateway(t, [ASLEEP]);
  const [report] = await letStart(t, { ...env, NOD_GATEWAY_WAIT_SECONDS: "1" });
  assert.match(report, /did not answer within 1 s/);
  assert.ok(requests.length > 1);
});

test("Nod waits for nothing when it uses no gateway", async (t) => {
  assert.deepEqual(await letStart(t, {}), []);
});
