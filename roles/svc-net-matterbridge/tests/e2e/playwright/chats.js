const { request, expect } = require("./onion-test");
const { apiFetchOnion, decodeDotenvQuotedValue, normalizeBaseUrl } = require("./personas");
const { isTorUrl } = require("./personas/utils/network");
const { resolveTimeout } = require("./timeouts");

const account = {
  username: decodeDotenvQuotedValue(process.env.ADMIN_USERNAME),
  password: decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
};

/**
 * Args:
 *   context: a Playwright request context.
 *   base: address of the chat.
 *
 * Returns:
 *   A function (method, path, body) that calls the JSON API of the chat, fails on an error status and resolves to
 *   the response.
 */
function caller(context, base) {
  return async (method, path, body) => {
    const response = await apiFetchOnion(context, `${base}${path}`, {
      method,
      data: body,
      failOnStatusCode: false,
      timeout: resolveTimeout(30_000),
    });
    expect(response.ok(), `${method} ${new URL(base).hostname}${path} answered HTTP ${response.status()}`).toBe(true);
    return response;
  };
}

/**
 * Args:
 *   base: address of the chat.
 *   login: receives a caller without credentials and resolves to { token, me }.
 *
 * Returns:
 *   { call, me, close } of a session that sends only the token. The login runs in a context of its own, because
 *   Mattermost prefers the cookie it sets there and then asks for a CSRF token.
 */
async function signIn(base, login) {
  const options = {
    ignoreHTTPSErrors: true,
    proxy: isTorUrl(base) ? { server: process.env.CHATS_TOR_PROXY } : undefined,
  };
  const guest = await request.newContext(options);
  const { token, me } = await login(caller(guest, base)).finally(() => guest.dispose());
  const context = await request.newContext({ ...options, extraHTTPHeaders: { Authorization: `Bearer ${token}` } });
  return { call: caller(context, base), me, close: () => context.dispose() };
}

/**
 * Returns:
 *   The administrator's Mattermost session: { signature, open(name), close() }. signature is how the bridge names
 *   the administrator in Matrix. open resolves to a channel with write(text), read(text) and clean().
 */
async function openMattermost() {
  const session = await signIn(normalizeBaseUrl(process.env.MATTERMOST_BASE_URL), async (call) => {
    const response = await call("POST", "/api/v4/users/login", {
      login_id: account.username,
      password: account.password,
    });
    return { token: response.headers().token, me: await response.json() };
  });
  const team = decodeDotenvQuotedValue(process.env.MATTERMOST_TEAM);
  return {
    signature: `${session.me.username}: `,
    close: async () => {
      await session.call("POST", "/api/v4/users/logout", {});
      await session.close();
    },
    open: async (name) => {
      const found = await session.call("GET", `/api/v4/teams/name/${team}/channels/name/${name}`);
      const { id } = await found.json();
      await session.call("POST", `/api/v4/channels/${id}/members`, { user_id: session.me.id });
      const written = [];
      return {
        write: async (text) => {
          const response = await session.call("POST", "/api/v4/posts", { channel_id: id, message: text });
          written.push((await response.json()).id);
        },
        read: async (text) => {
          const response = await session.call("GET", `/api/v4/channels/${id}/posts?per_page=60`);
          return Object.values((await response.json()).posts)
            .map((post) => post.message)
            .filter((message) => message.includes(text));
        },
        clean: async () => {
          for (const post of written) {
            await session.call("DELETE", `/api/v4/posts/${post}`);
          }
        },
      };
    },
  };
}

/**
 * Returns:
 *   The administrator's Matrix session: { signature, open(name), openPrivate(), close() }. signature is how the
 *   bridge names the administrator in Mattermost. open and openPrivate resolve to a room with write(text),
 *   read(text) and clean().
 */
async function openMatrix() {
  const session = await signIn(normalizeBaseUrl(process.env.MATRIX_BASE_URL), async (call) => {
    const response = await call("POST", "/_matrix/client/v3/login", {
      type: "m.login.password",
      identifier: { type: "m.id.user", user: account.username },
      password: account.password,
    });
    const answer = await response.json();
    return { token: answer.access_token, me: answer.user_id };
  });
  const server = session.me.slice(session.me.indexOf(":") + 1);
  const room = (id, leave) => {
    const path = `/_matrix/client/v3/rooms/${encodeURIComponent(id)}`;
    const written = [];
    return {
      write: async (text) => {
        const response = await session.call("PUT", `${path}/send/m.room.message/${crypto.randomUUID()}`, {
          msgtype: "m.text",
          body: text,
        });
        written.push((await response.json()).event_id);
      },
      read: async (text) => {
        const response = await session.call("GET", `${path}/messages?dir=b&limit=60`);
        return (await response.json()).chunk
          .filter((event) => event.type === "m.room.message")
          .map((event) => String(event.content.body))
          .filter((body) => body.includes(text));
      },
      clean: async () => {
        for (const event of written) {
          await session.call("PUT", `${path}/redact/${encodeURIComponent(event)}/${crypto.randomUUID()}`, {});
        }
        if (leave) {
          await session.call("POST", `${path}/leave`, {});
        }
      },
    };
  };
  return {
    signature: `\`${session.me}\`: `,
    close: async () => {
      await session.call("POST", "/_matrix/client/v3/logout", {});
      await session.close();
    },
    open: async (name) => {
      const address = encodeURIComponent(`#${name}:${server}`);
      const joined = await session.call("POST", `/_matrix/client/v3/join/${address}`, {});
      return room((await joined.json()).room_id, false);
    },
    openPrivate: async () => {
      const created = await session.call("POST", "/_matrix/client/v3/createRoom", { preset: "private_chat" });
      return room((await created.json()).room_id, true);
    },
  };
}

module.exports = { openMattermost, openMatrix };
