const http = require("node:http");

const { LEFT, MARKER, run } = require("../../../../../files/javascript/upload_accounts");

const TOKEN = "Bearer root-token";
const ROLE = { administrator: 0, moderator: 1, user: 2 };
class PeerTube {
  constructor() {
    this.accounts = [];
    this.calls = [];
    this.onCreate = () => {};
  }

  add({ channel = `${this.accounts.length}_channel`, password, ...fields }) {
    const account = {
      id: this.accounts.length + 1,
      email: `${fields.username}@example.test`,
      role: ROLE.user,
      quota: -1,
      blocked: false,
      blockedReason: null,
      pluginAuth: null,
      marker: null,
      hash: password === undefined ? null : `hash of ${password}`,
      channels: [channel],
      ...fields,
    };
    this.accounts.push(account);
    return account;
  }

  named(username) {
    return this.accounts.find((account) => account.username === username);
  }

  signsIn(username, password) {
    const account = this.named(username);
    const known = account !== undefined && account.pluginAuth === null && account.hash === `hash of ${password}`;
    return known && !account.blocked;
  }

  database({ statement, values: [first, marker] }) {
    if (statement === "held") {
      return this.accounts
        .filter((account) => first.map(String).includes(account.username) || account.marker === marker)
        .map(({ hash, ...account }) => ({ ...account, password: hash }));
    }
    const account = this.accounts.find(({ id, pluginAuth }) => id === first && pluginAuth === null);
    if (account === undefined) return [];
    account.marker = marker;
    return [{ id: account.id }];
  }

  users(method, target, body) {
    const [, id, action] = target.split("/");
    if (method === "POST" && id === undefined) return this.create(body);
    const account = this.accounts.find((candidate) => candidate.id === Number(id));
    if (method === "GET") {
      return [200, {
        id: account.id,
        username: account.username,
        email: account.email,
        role: { id: account.role },
        videoQuota: account.quota,
        blockedReason: account.blockedReason,
        videoChannels: account.channels.map((name) => ({ name })),
      }];
    }
    if (action === "block") Object.assign(account, { blocked: true, blockedReason: body.reason });
    if (action === "unblock") Object.assign(account, { blocked: false, blockedReason: null });
    if (method === "PUT") {
      if (body.password !== undefined) account.hash = `hash of ${body.password}`;
      if (body.email !== undefined) account.email = body.email;
      if (body.videoQuota !== undefined) account.quota = body.videoQuota;
    }
    return [204];
  }

  create({ username, email, password, role, videoQuota, channelName }) {
    if (password.length < 8) {
      const invalid = { password: { value: password } };
      return [400, { detail: "Incorrect request parameters: password", "invalid-params": invalid }];
    }
    if (this.accounts.some(({ channels }) => channels.includes(channelName))) {
      return [409, { detail: `Channel with name ${channelName} already exists.` }];
    }
    const account = this.add({ username, email, password, role, quota: videoQuota, channel: channelName });
    this.onCreate(account);
    return [200, { user: { id: account.id } }];
  }

  async answer(request, response) {
    const chunks = [];
    for await (const chunk of request) chunks.push(chunk);
    const text = Buffer.concat(chunks).toString();
    const body = text ? JSON.parse(text) : undefined;
    const reply = (status, value) => response.writeHead(status).end(value && JSON.stringify(value));
    this.calls.push(`${request.method} ${request.url}`);
    if (request.headers.authorization !== TOKEN) return reply(401, { detail: "not signed in" });
    return reply(...this.users(request.method, request.url.replace("/api/v1/users", ""), body));
  }

  async start() {
    this.server = http.createServer((request, response) => this.answer(request, response));
    await new Promise((resolve) => this.server.listen(0, "127.0.0.1", resolve));
  }

  stop() {
    this.server.close();
  }

  load(name) {
    const peertube = this;
    const Client = class {
      constructor({ host, password }) { this.settings = { host, password }; }
      async connect() {
        const { host, password } = this.settings;
        if (host !== "database") throw Object.assign(new Error(`no ${host} for ${password}`), { code: "ENOTFOUND" });
      }
      async end() {}
      async query(statement, values) { return { rows: peertube.database({ statement, values }) }; }
    };
    return { pg: { Client }, bcrypt: { compare: async (password, hash) => hash === `hash of ${password}` } }[name];
  }

  run(input) {
    this.calls = [];
    return run(input, (name) => this.load(name));
  }

  /**
   * Run the program with a payload the deploy could send.
   * @param {object[]} accounts - the listed accounts.
   * @param {object} [settings] - payload values that differ from the stand-in's.
   * @returns {Promise<object>} the outcome of the program.
   */
  deploy(accounts, settings = {}) {
    const { port } = this.server.address();
    return this.run(JSON.stringify({
      url: `http://127.0.0.1:${port}`,
      headers: { Host: "video.example.test", Authorization: TOKEN },
      role: ROLE.user,
      timeout_ms: 5_000,
      database: { host: "database" },
      sql: { held: "held", claim: "claim" },
      accounts,
      ...settings,
    }));
  }
}

module.exports = { LEFT, MARKER, PeerTube, ROLE };
