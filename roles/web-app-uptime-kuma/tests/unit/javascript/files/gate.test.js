const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const Module = require("node:module");
const path = require("node:path");

const source = path.resolve(__dirname, "../../../../../../roles/web-app-uptime-kuma/files/javascript/gate.js");
const SECRET = "s".repeat(48);
const AT_THE_PROXY = { "x-gate": SECRET };
const PAST_THE_PROXY = {};
const SIGNED_OUT = null;
const SIGNED_IN = 1;
const MAPPED = { "status.example.test": "default", "internal.example.test": "internal" };
const COMPLETE = {
  UPTIME_KUMA_GATED: "true",
  UPTIME_KUMA_GATE_HEADER: "X-Gate",
  UPTIME_KUMA_GATE_SECRET: SECRET,
  UPTIME_KUMA_PUBLIC_PAGE: "default",
};

const isBelow = (url, path) => url === path || url.startsWith(`${path}/`);

/**
 * @param {object} environment changes to the complete environment; undefined removes a variable.
 * Returns the app as the preload leaves it: its settings, `greet` for what a
 * browser learns before anybody signed in at the app, `visit` for one
 * request to a page, `poll` for one request to the socket interface, `connect`
 * for one connection of the transport and `open` for one socket on it.
 */
function load(environment) {
  const stored = { disableAuth: "stored", entryPage: "dashboard" };
  const Settings = { get: async (key) => stored[key] };
  const routes = [];
  const sockets = [];
  const engine = Object.assign(new EventEmitter(), { polls: [], use: (handler) => engine.polls.push(handler) });
  const server = {
    app: {
      use: (paths, handler) => routes.push([(url) => [paths].flat().some((path) => isBelow(url, path)), handler]),
      get: (paths, handler) => routes.push([(url) => paths.includes(url), handler]),
    },
    io: { engine, use: (handler) => sockets.push(handler) },
  };
  const client = {
    sendInfo: async (socket, hideVersion) => socket.emit("info", hideVersion ? {} : { version: "1.2.3" }),
  };
  const modules = {
    "/app/server/client": client,
    "/app/server/settings": { Settings },
    "/app/server/uptime-kuma-server": { UptimeKumaServer: { getInstance: () => server } },
    "/app/server/model/status_page": { domainMappingList: MAPPED },
  };
  const loadModule = Module._load;
  const before = { ...process.env };
  Module._load = (request, ...rest) => modules[request] ?? loadModule(request, ...rest);
  Object.assign(process.env, COMPLETE, environment);
  for (const [name, value] of Object.entries(environment)) if (value === undefined) delete process.env[name];
  delete require.cache[source];
  try {
    require(source);
  } finally {
    Module._load = loadModule;
    process.env = before;
  }
  return {
    Settings,
    async greet() {
      const socket = new EventEmitter();
      const infos = [];
      socket.on("info", (info) => infos.push(info));
      await client.sendInfo(socket, true);
      return infos;
    },
    poll(headers) {
      let refusal;
      for (const handler of engine.polls) handler({ headers }, {}, (error) => (refusal ??= error));
      return refusal === undefined;
    },
    connect() {
      const connection = Object.assign(new EventEmitter(), { isOpen: true });
      connection.close = () => {
        connection.isOpen = false;
        connection.emit("close");
      };
      engine.emit("connection", connection);
      return connection;
    },
    visit(url, headers) {
      const request = { headers, hostname: headers.host };
      let status = 200;
      for (const [matches, handler] of routes) {
        if (!matches(url)) continue;
        let proceeds = false;
        handler(request, { sendStatus: (code) => (status = code) }, () => (proceeds = true));
        if (!proceeds) return status;
      }
      return status;
    },
    open(headers, userID) {
      const events = [];
      const socket = { handshake: { headers }, userID, use: (handler) => events.push(handler) };
      for (const handler of sockets) handler(socket, assert.ifError);
      return {
        allows(...event) {
          let error;
          for (const handler of events) handler(event, (reason) => (error ??= reason));
          return error === undefined;
        },
      };
    },
  };
}

test("an incomplete environment stops the server", () => {
  for (const name of Object.keys(COMPLETE)) {
    assert.throws(() => load({ [name]: undefined }), /not complete/, name);
  }
  assert.throws(() => load({ UPTIME_KUMA_GATED: "yes" }), /not complete/);
  assert.throws(() => load({ UPTIME_KUMA_GATE_SECRET: "" }), /not complete/);
});

test("the gate, not the database, decides whether the app asks for a password", async () => {
  assert.equal(await load({}).Settings.get("disableAuth"), true);
  assert.equal(await load({ UPTIME_KUMA_GATED: "false" }).Settings.get("disableAuth"), false);
  assert.equal(await load({}).Settings.get("entryPage"), "dashboard");
});

test("behind the gate every request to the socket interface needs the header of the proxy", () => {
  const app = load({});
  assert.equal(app.poll(PAST_THE_PROXY), false);
  assert.equal(app.poll({ "x-gate": `${SECRET}s` }), false);
  assert.equal(app.poll({ "x-gate": "undefined" }), false);
  assert.equal(app.poll(AT_THE_PROXY), true);
  assert.equal(load({ UPTIME_KUMA_GATED: "false" }).poll(PAST_THE_PROXY), true);
});

test("behind the gate a connection ends after a while, so the browser comes back through the gate", (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });
  const gated = load({}).connect();
  const open = load({ UPTIME_KUMA_GATED: "false" }).connect();
  context.mock.timers.tick(60 * 1000);
  assert.equal(gated.isOpen, true);
  context.mock.timers.tick(4 * 60 * 1000);
  assert.equal(gated.isOpen, false);
  assert.equal(open.isOpen, true);
});

test("the version greets the browser behind the gate, so coming back does not reload its page", async () => {
  assert.deepEqual(await load({}).greet(), [{ version: "1.2.3" }]);
  assert.deepEqual(await load({ UPTIME_KUMA_GATED: "false" }).greet(), [{}]);
});

test("without the gate a visitor can sign in at the app and nothing else", () => {
  const app = load({ UPTIME_KUMA_GATED: "false" });
  const visitor = app.open(PAST_THE_PROXY, SIGNED_OUT);
  for (const event of ["login", "loginByToken", "needSetup"]) assert.equal(visitor.allows(event), true, event);
  for (const event of ["setup", "getIncidentHistory", "anything new", 7]) {
    assert.equal(visitor.allows(event), false, event);
    assert.equal(app.open(PAST_THE_PROXY, SIGNED_IN).allows(event), true, event);
    assert.equal(app.open(AT_THE_PROXY, SIGNED_OUT).allows(event), true, event);
  }
});

test("nobody opens a tunnel from outside to the app", () => {
  assert.equal(load({}).open(AT_THE_PROXY, SIGNED_IN).allows("cloudflared_start", "token"), false);
});

test("the front page shows a visitor no closed page that is mapped to the address", () => {
  const app = load({ UPTIME_KUMA_GATED: "false" });
  for (const url of ["/", "/api/entry-page"]) {
    assert.equal(app.visit(url, { host: "status.example.test" }), 200, url);
    assert.equal(app.visit(url, { host: "other.example.test" }), 200, url);
    assert.equal(app.visit(url, { host: "internal.example.test" }), 403, url);
    assert.equal(app.visit(url, { ...AT_THE_PROXY, host: "internal.example.test" }), 200, url);
  }
});

test("a visitor reaches the public status page and no other", () => {
  const app = load({});
  for (const url of ["/status/default", "/api/status-page/default", "/api/status-page/heartbeat/default", "/icon.svg"]) {
    assert.equal(app.visit(url, PAST_THE_PROXY), 200, url);
  }
  for (const url of ["/status", "/status/internal", "/status/default-2", "/api/status-page/internal", "/api/badge/1/status"]) {
    assert.equal(app.visit(url, PAST_THE_PROXY), 403, url);
    assert.equal(app.visit(url, AT_THE_PROXY), 200, url);
  }
});

test("without a public page every status page is closed", () => {
  const app = load({ UPTIME_KUMA_GATED: "false", UPTIME_KUMA_PUBLIC_PAGE: "" });
  assert.equal(app.visit("/status/default", PAST_THE_PROXY), 403);
  assert.equal(app.visit("/api/status-page/default", PAST_THE_PROXY), 403);
});

test("the metrics need the proxy behind the gate and keep the app's own check without it", () => {
  assert.equal(load({}).visit("/metrics", PAST_THE_PROXY), 403);
  assert.equal(load({}).visit("/metrics", AT_THE_PROXY), 200);
  assert.equal(load({ UPTIME_KUMA_GATED: "false" }).visit("/metrics", PAST_THE_PROXY), 200);
});
