"use strict";

const textOf = ({ level, unit, server, at }) => `${level.toUpperCase()}: ${unit} on ${server}, ${at}`;

/**
 * @param {Function} request of the engine
 * @returns {Record<string, {title: string, send: (settings: {url: string, token: string, to: string}, alarm: object) => Promise<unknown>}>}
 */
const senders = (request) => ({
  telegram: {
    title: "Telegram",
    send: ({ url, token, to }, alarm) =>
      request(`${url}/bot${token}/sendMessage`, { method: "POST", json: { chat_id: to, text: textOf(alarm) }, secretPath: true }),
  },
  matrix: {
    title: "Matrix",
    send: ({ url, token, to }, alarm) =>
      request(`${url}/_matrix/client/v3/rooms/${encodeURIComponent(to)}/send/m.room.message/${encodeURIComponent(alarm.id)}`, {
        method: "PUT",
        headers: { Authorization: `Bearer ${token}` },
        json: { msgtype: "m.text", body: textOf(alarm) },
      }),
  },
});

module.exports = { senders };
