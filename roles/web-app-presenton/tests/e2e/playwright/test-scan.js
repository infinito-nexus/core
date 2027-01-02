const { test, expect } = require("@playwright/test");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { env, signIn } = require("./_shared");

const SENTENCE = "Der Chor sucht drei neue Stimmen";

test.use({ ignoreHTTPSErrors: true });

test("administrator: the text of an uploaded picture is read without a foreign host", async ({ page, context }) => {
  skipUnlessServiceEnabled("mock");
  test.setTimeout(resolveTimeout(180_000)); // slowest step: the text recognition, which starts a worker per processor core

  const sheet = await context.newPage();
  await sheet.setContent(`<body style="background: white; font: 48px serif">${SENTENCE}</body>`);
  const picture = (await sheet.screenshot()).toString("base64");
  await sheet.close();

  await signIn(page, env.adminUsername, env.adminPassword);
  const { status, text } = await page.evaluate(async (encoded) => {
    const form = new FormData();
    form.append("files", new File([Uint8Array.from(atob(encoded), (sign) => sign.charCodeAt(0))], "scan.png", { type: "image/png" }));
    const uploaded = await fetch("/api/v1/ppt/files/upload", { method: "POST", body: form });
    const read = await fetch("/api/v1/ppt/files/decompose", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_paths: await uploaded.json(), language: "German (Deutsch)" }),
    });
    const answer = await read.json();
    if (!read.ok) return { status: read.status, text: JSON.stringify(answer) };
    const shown = await fetch("/api/read-file", { method: "POST", body: JSON.stringify({ filePath: answer[0].file_path }) });
    return { status: shown.status, text: await shown.text() };
  }, picture);

  expect(status, `reading the picture answered ${text}`).toBe(200);
  expect(text).toContain(SENTENCE);
});
