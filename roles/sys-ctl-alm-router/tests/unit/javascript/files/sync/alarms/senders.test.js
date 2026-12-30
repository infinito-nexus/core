"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { senders } = require("../../../../../../files/javascript/sync/alarms/senders");
const { SETTINGS } = require("./_world");

const ALARM = { id: "a/1", unit: "web.service", server: "host-1", level: "error", at: "2026-01-01T00:00:00+00:00" };

async function sent(way) {
  const calls = [];
  await senders(async (...call) => calls.push(call))[way].send(SETTINGS[way], ALARM);
  return calls[0];
}

test("Telegram gets the message for the chat, and its token stays out of every error", async () => {
  const [url, options] = await sent("telegram");
  assert.equal(url, "https://telegram.example/bot123:hidden/sendMessage");
  assert.deepEqual(options, {
    method: "POST",
    json: { chat_id: "42", text: "ERROR: web.service on host-1, 2026-01-01T00:00:00+00:00" },
    secretPath: true,
  });
});

test("Matrix gets the message under the id of the alarm, so that the server knows a repeated one", async () => {
  const [url, options] = await sent("matrix");
  assert.equal(url, "https://matrix.example/_matrix/client/v3/rooms/!room%3Aexample/send/m.room.message/a%2F1");
  assert.deepEqual([options.method, options.headers.Authorization, options.json.msgtype], ["PUT", "Bearer matrix-token", "m.text"]);
});
