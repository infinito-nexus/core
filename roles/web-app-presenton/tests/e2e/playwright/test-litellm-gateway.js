const { test, expect } = require("@playwright/test");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { env, createPresentation, removePresentation, signIn } = require("./_shared");

test.use({ ignoreHTTPSErrors: true });

/**
 * Args:
 *   page: a signed-in page of the app.
 *   id: the presentation whose outline is asked for.
 *
 * Returns:
 *   The first event that carries text of the model or an error.
 */
function firstModelEvent(page, id) {
  return page.evaluate(async (presentation) => {
    const response = await fetch(`/api/v1/ppt/outlines/stream/${presentation}`);
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let text = "";
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) return { type: "end", status: response.status };
        text += value;
        const events = text.split("\n\n");
        text = events.pop();
        for (const event of events) {
          const data = JSON.parse(event.slice(event.indexOf("data: ") + "data: ".length));
          if (data.type === "error" || (data.type === "chunk" && data.chunk.trim())) return data;
        }
      }
    } finally {
      await reader.cancel();
    }
  }, id);
}

test("administrator: the outline is written by the platform's model gateway", async ({ page }) => {
  skipUnlessServiceEnabled("litellm");
  test.setTimeout(resolveTimeout(300_000)); // slowest step: a cold local model behind the gateway

  await signIn(page, env.adminUsername, env.adminPassword);
  const id = await createPresentation(page, "One slide about a choir.");
  try {
    const event = await firstModelEvent(page, id);
    expect(event.type, `the gateway must answer with text, got ${JSON.stringify(event)}`).toBe("chunk");
  } finally {
    await removePresentation(page, id);
  }
});
