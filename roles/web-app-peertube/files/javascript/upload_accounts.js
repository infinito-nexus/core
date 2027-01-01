const { readFileSync } = require("node:fs");

const MARKER = "infinito-upload-account";
const LEFT = "This account left the upload accounts of the inventory.";

function refuse(condition, reason) {
  if (condition) throw new Error(reason);
}

function reasonOf(answer) {
  try {
    return JSON.parse(answer).detail;
  } catch {
    return "without a reason";
  }
}

/**
 * Send one call to the user administration of PeerTube.
 * @param {object} payload - see run.
 * @param {string} method - request method.
 * @param {string} path - path below /api/v1/users.
 * @param {object} [body] - JSON body.
 * @returns {Promise<object|undefined>} the decoded answer; an error names the status and PeerTube's reason only.
 */
async function callUsers(payload, method, path, body) {
  const response = await fetch(`${payload.url}/api/v1/users${path}`, {
    method,
    headers: { ...payload.headers, "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(payload.timeout_ms),
  });
  const answer = await response.text();
  refuse(!response.ok, `PeerTube answered ${response.status}: ${reasonOf(answer)}`);
  return answer ? JSON.parse(answer) : undefined;
}

async function claim(id, payload, tools) {
  const claimed = await tools.query(payload.sql.claim, [id, MARKER]);
  refuse(claimed.length !== 1, "the account was handed to a sign-in plugin");
}

async function create(account, payload, tools) {
  const { user } = await tools.call("POST", "", {
    username: account.username,
    email: account.email,
    password: account.password,
    role: payload.role,
    videoQuota: account.quota,
    channelName: account.channel,
  });
  await claim(user.id, payload, tools);
  return ["created"];
}

async function converge(account, held, payload, tools) {
  if (!held) return create(account, payload, tools);

  const foreign = `the PeerTube account ${account.username} belongs to somebody else`;
  refuse(held.pluginAuth !== null, foreign);
  const samePassword = await tools.matches(account.password, held.password);
  refuse(held.marker !== MARKER && !samePassword, foreign);

  const current = await tools.call("GET", `/${held.id}`);
  refuse(current.role.id !== payload.role, `the PeerTube account ${account.username} holds another role than User`);
  refuse(
    !current.videoChannels.some(({ name }) => name === account.channel),
    `the PeerTube account ${account.username} has no channel ${account.channel}, and PeerTube cannot rename one`,
  );
  refuse(
    held.blocked && current.blockedReason !== LEFT,
    `the PeerTube account ${account.username} was blocked by hand`,
  );

  const done = [];
  if (held.marker !== MARKER) {
    await claim(held.id, payload, tools);
    done.push("claimed");
  }
  const change = {
    ...(!samePassword && { password: account.password }),
    ...(current.email !== account.email && { email: account.email }),
    ...(current.videoQuota !== account.quota && { videoQuota: account.quota }),
  };
  const fields = Object.keys(change);
  if (fields.length > 0) {
    await tools.call("PUT", `/${held.id}`, change);
    done.push(`updated: ${fields.join(", ")}`);
  }
  if (held.blocked) {
    await tools.call("POST", `/${held.id}/unblock`);
    done.push("unblocked");
  }
  return done;
}

/**
 * Block every upload account that left the list, then converge every listed one.
 * @param {object} payload - see run.
 * @param {object} tools - call(method, path, body), query(sql, values) and matches(password, hash).
 * @returns {Promise<{changed: string[], problems: string[]}>} what was done and what was refused, by name.
 */
async function reconcile(payload, tools) {
  const usernames = payload.accounts.map(({ username }) => username);
  const rows = await tools.query(payload.sql.held, [usernames, MARKER]);
  const changed = [];
  const problems = [];
  const attempt = async (name, step) => {
    try {
      changed.push(...(await step()).map((done) => `${name} ${done}`));
    } catch (error) {
      problems.push(`${name}: ${error.message}`);
    }
  };

  const left = rows.filter(
    (row) => row.marker === MARKER && row.pluginAuth === null && !row.blocked && !usernames.includes(row.username),
  );
  for (const row of left) {
    await attempt(row.username, async () => {
      await tools.call("POST", `/${row.id}/block`, { reason: LEFT });
      return ["blocked"];
    });
  }
  for (const account of payload.accounts) {
    const held = rows.find(({ username }) => username === account.username);
    await attempt(account.key, () => converge(account, held, payload, tools));
  }
  return { changed, problems };
}

/**
 * Reconcile the accounts of a payload.
 * @param {string} input - the payload as JSON.
 * @param {function(string): object} load - returns the modules pg and bcrypt of PeerTube.
 * @returns {Promise<object>} see reconcile; an unexpected error is named by its code only.
 *
 * Payload:
 *   url, headers: PeerTube inside its own network namespace and the signed-in headers of root.
 *   role: PeerTube id of the role User.
 *   database: connection settings of node-postgres.
 *   sql: {held, claim}, the statements of files/sql/upload/.
 *   timeout_ms: limit of one call.
 *   accounts: [{key, username, email, password, channel, quota}] of the lookup peertube_upload_accounts.
 */
async function run(input, load) {
  try {
    const payload = JSON.parse(input);
    const { Client } = load("pg");
    const { compare } = load("bcrypt");
    const client = new Client(payload.database);
    await client.connect();
    try {
      return await reconcile(payload, {
        call: (method, path, body) => callUsers(payload, method, path, body),
        query: async (sql, values) => (await client.query(sql, values)).rows,
        matches: compare,
      });
    } finally {
      await client.end();
    }
  } catch (error) {
    return { changed: [], problems: [`the reconciliation stopped: ${error.code ?? error.name}`] };
  }
}

async function main() {
  const outcome = await run(readFileSync(0, "utf8"), require);
  process.stdout.write(JSON.stringify(outcome));
  process.exitCode = outcome.problems.length > 0 ? 1 : 0;
}

if (require.main === undefined) main();

module.exports = { LEFT, MARKER, run };
