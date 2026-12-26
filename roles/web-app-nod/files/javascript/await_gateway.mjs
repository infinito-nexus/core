import { setTimeout as delay } from "node:timers/promises";

const POLL_MS = 1_000;
const REQUEST_MS = 5_000;

async function answers(url, key) {
  try {
    const { ok } = await fetch(`${url}/models`, {
      headers: { authorization: `Bearer ${key}`, connection: "close" },
      signal: AbortSignal.timeout(REQUEST_MS),
    });
    return ok;
  } catch {
    return false;
  }
}

/**
 * Env:
 *   OPENAI_COMPATIBLE_BASE_URL  model gateway of Nod, absent when it uses none
 *   OPENAI_COMPATIBLE_API_KEY   key of Nod at that gateway
 *   NOD_GATEWAY_WAIT_SECONDS    how long the start of Nod waits for it at most
 * Returns: nothing; the gateway lists its models or the time is up.
 */
async function awaitGateway({ OPENAI_COMPATIBLE_BASE_URL, OPENAI_COMPATIBLE_API_KEY, NOD_GATEWAY_WAIT_SECONDS }) {
  if (!OPENAI_COMPATIBLE_BASE_URL) return;
  const deadline = Date.now() + Number(NOD_GATEWAY_WAIT_SECONDS) * 1_000;
  while (!(await answers(OPENAI_COMPATIBLE_BASE_URL, OPENAI_COMPATIBLE_API_KEY))) {
    if (Date.now() >= deadline) {
      console.error(`the model gateway did not answer within ${NOD_GATEWAY_WAIT_SECONDS} s, so Nod starts without a model`);
      return;
    }
    await delay(POLL_MS);
  }
}

await awaitGateway(process.env);
