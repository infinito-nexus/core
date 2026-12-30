const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const plugin = require(path.join(
  PROJECT_ROOT,
  "roles/web-app-etherpad/files/javascript/ep_infinito_sso/index.js",
));

const REFRESH_MS = 100;
const SESSION_MS = 1000 * REFRESH_MS;
const SECRET = "proxy-secret";
const ADMINISTRATORS = "/roles/web-app-etherpad/administrator";
const USERS = "/roles/web-app-etherpad/user";

const WITHOUT_GUESTS = { proxySecret: SECRET, guestPaths: [] };
const WITH_GUESTS = { proxySecret: SECRET, guestPaths: ["/p/"] };

const GATE = { secret: SECRET, path: "/" };
const GATE_PAD = { secret: SECRET, path: "/p/pad" };
const CONTAINER_PORT = { secret: undefined, path: "/" };
const BIBER = { ...GATE, username: "biber", groups: USERS };
const BOSS = { ...GATE, username: "boss", groups: ADMINISTRATORS };

function configure({ proxySecret, guestPaths }) {
  plugin.loadSettings("loadSettings", {
    settings: {
      cookie: { sessionRefreshInterval: REFRESH_MS },
      ep_infinito_sso: {
        proxySecret,
        administratorGroup: ADMINISTRATORS,
        logoutUrl: "https://logout.example.test/?a=1&b=2",
        guestPaths,
      },
    },
  });
}

function request({ secret, path: requestPath, username, groups, name, user, authorization }) {
  const headers = {
    "x-infinito-sso-proxy": secret,
    "x-forwarded-preferred-username": username,
    "x-forwarded-groups": groups,
    "x-forwarded-name": name,
    authorization,
  };
  const session = { cookie: { originalMaxAge: SESSION_MS }, ...(user && { user }) };
  const sessionStore = { destroyed: [] };
  sessionStore.destroy = function (id, done) {
    this.destroyed.push(id);
    done();
  };
  return { path: requestPath, headers, session, sessionID: "visit", sessionStore };
}

function authenticate(req) {
  return { accepted: plugin.authenticate("authenticate", { req }), user: req.session.user };
}

test("the headers of the gate sign a person in with the rights of the groups", () => {
  configure(WITHOUT_GUESTS);
  assert.deepEqual(authenticate(request(BIBER)), {
    accepted: true,
    user: { username: "biber", is_admin: false, origin: "gate" },
  });
  assert.deepEqual(authenticate(request({ ...BOSS, groups: `${USERS},${ADMINISTRATORS}` })), {
    accepted: true,
    user: { username: "boss", is_admin: true, origin: "gate" },
  });
});

test("a group that only resembles the administrator group grants nothing", () => {
  configure(WITHOUT_GUESTS);
  [`${ADMINISTRATORS}-readonly`, ADMINISTRATORS.slice(1), ADMINISTRATORS.toUpperCase()].forEach((groups) => {
    assert.equal(authenticate(request({ ...BIBER, groups })).user.is_admin, false, groups);
  });
});

test("identity headers without the proxy secret are ignored", () => {
  configure(WITHOUT_GUESTS);
  [undefined, "", "wrong", `${SECRET}x`, SECRET.toUpperCase()].forEach((secret) => {
    assert.deepEqual(
      authenticate(request({ ...BOSS, secret })),
      { accepted: undefined, user: undefined },
      String(secret),
    );
  });
});

test("without a configured secret no header signs anybody in", () => {
  configure({ proxySecret: null, guestPaths: [] });
  [undefined, "", "null"].forEach((secret) => {
    assert.equal(authenticate(request({ ...BOSS, secret })).accepted, undefined, String(secret));
  });
});

test("the gate without an identity is refused outside the guest paths", () => {
  configure(WITH_GUESTS);
  assert.equal(plugin.preAuthorize("preAuthorize", { req: request(GATE) }), false);
  assert.equal(plugin.preAuthorize("preAuthorize", { req: request({ ...GATE, path: "/admin/" }) }), false);
  assert.equal(plugin.preAuthorize("preAuthorize", { req: request(GATE_PAD) }), undefined);
  assert.equal(plugin.preAuthorize("preAuthorize", { req: request(BIBER) }), undefined);
});

test("the administration is refused at the gate in every spelling to everybody but administrators", () => {
  configure(WITHOUT_GUESTS);
  ["/admin", "/admin/settings", "/Admin/", "/ADMIN-auth/"].forEach((requestPath) => {
    const refused = (options) => plugin.preAuthorize("preAuthorize", { req: request({ ...options, path: requestPath }) });
    assert.equal(refused(BIBER), false, requestPath);
    assert.equal(refused(BOSS), undefined, requestPath);
    assert.equal(refused(CONTAINER_PORT), undefined, requestPath);
  });
});

test("a path that climbs with dots is refused", () => {
  configure(WITH_GUESTS);
  const refused = (requestPath) =>
    plugin.preAuthorize("preAuthorize", { req: request({ ...BOSS, path: requestPath }) });
  ["/api/../p/pad", "/p/%2e%2E/api", "/p/pad%2F..%2fadmin", "/p/.."].forEach((requestPath) => {
    assert.equal(refused(requestPath), false, requestPath);
  });
  ["/p/a..b", "/p/pad...", "/static/js/index.min.js"].forEach((requestPath) => {
    assert.equal(refused(requestPath), undefined, requestPath);
  });
});

test("the address the proxy saw replaces the address a browser claims", () => {
  configure(WITHOUT_GUESTS);
  const forwarded = (realIp) => {
    const req = request(BIBER);
    req.headers["x-forwarded-for"] = "192.0.2.66, 192.0.2.1";
    req.headers["x-real-ip"] = realIp;
    plugin.preAuthorize("preAuthorize", { req });
    return req.headers["x-forwarded-for"];
  };
  assert.equal(forwarded("192.0.2.1"), "192.0.2.1");
  assert.equal(forwarded(undefined), "192.0.2.66, 192.0.2.1");
});

test("a person from the gate is the same author in every browser", () => {
  configure(WITHOUT_GUESTS);
  const author = (user) => {
    const context = { dbKey: "t.browser", token: "t.browser", user };
    assert.equal(plugin.getAuthorId("getAuthorId", context), undefined);
    return context.dbKey;
  };
  const member = (username) => author({ username, is_admin: false, origin: "gate" });
  assert.equal(member("biber"), member("biber"));
  assert.notEqual(member("biber"), member("Biber"));
  assert.notEqual(member("biber"), "t.browser");
  assert.equal(author({ username: "guest", is_admin: false, origin: "guest" }), "t.browser");
  assert.equal(author({ username: "administrator", is_admin: true }), "t.browser");
  assert.equal(author(undefined), "t.browser");
});

test("the author key of the longest user name fits into the database", () => {
  configure(WITHOUT_GUESTS);
  const context = { user: { username: "ä".repeat(255), is_admin: false, origin: "gate" } };
  plugin.getAuthorId("getAuthorId", context);
  assert.ok(`token2author:${context.dbKey}`.length <= 100, context.dbKey);
});

test("a file that names its own authors is not imported", () => {
  class ImportError extends Error {}
  const load = (fileEnding) => plugin.import("import", { fileEnding, ImportError });
  assert.throws(() => load(".etherpad"), ImportError);
  [".txt", ".html", ".docx"].forEach((ending) => assert.equal(load(ending), undefined, ending));
});

test("a guest may change a pad at a guest path and nothing else", async () => {
  configure(WITH_GUESTS);
  const pad = request(GATE_PAD);
  assert.deepEqual(authenticate(pad), {
    accepted: true,
    user: { username: "guest", is_admin: false, origin: "guest" },
  });
  assert.equal(await plugin.authorize("authorize", { req: pad }), "modify");
  const start = request({ ...GATE, user: pad.session.user });
  assert.equal(await plugin.authorize("authorize", { req: start }), false);
});

test("the session of a guest ends with the lease, the session of a member does not", async () => {
  configure(WITH_GUESTS);
  const visit = async (options, originalMaxAge) => {
    const req = request(options);
    req.session.cookie.originalMaxAge = originalMaxAge;
    authenticate(req);
    await plugin.authorize("authorize", { req });
    return { maxAge: req.session.cookie.maxAge, destroyed: req.sessionStore.destroyed };
  };
  const lease = 2 * REFRESH_MS;
  assert.deepEqual(await visit(GATE_PAD, SESSION_MS), { maxAge: lease, destroyed: ["visit"] });
  assert.deepEqual(await visit(GATE_PAD, lease), { maxAge: undefined, destroyed: [] });
  const member = { ...BIBER, path: "/p/pad" };
  assert.deepEqual(await visit(member, SESSION_MS), { maxAge: undefined, destroyed: [] });
});

test("without single sign-on a guest opens a pad, and only a local password opens the rest", () => {
  configure({ proxySecret: null, guestPaths: ["/p/"] });
  const pad = { path: "/p/pad" };
  assert.deepEqual(authenticate(request(pad)), {
    accepted: true,
    user: { username: "guest", is_admin: false, origin: "guest" },
  });
  assert.equal(authenticate(request({ ...pad, authorization: "Basic eA==" })).accepted, undefined);
  assert.equal(authenticate(request({ path: "/" })).accepted, undefined);
  assert.equal(authenticate(request({ path: "/admin-auth/" })).accepted, undefined);
});

const NAVIGATION = "text/html,application/xhtml+xml,*/*;q=0.8";

function refuse({ accept, authorization, query = {} }) {
  const answer = {};
  const res = {
    status(code) {
      answer.status = code;
      return this;
    },
    type(name) {
      answer.type = name;
      return this;
    },
    send(body) {
      answer.body = body;
    },
  };
  const handled = plugin.authnFailure("authnFailure", { req: { headers: { accept, authorization }, query }, res });
  return { handled, answer };
}

test("a browser without a password gets a page with the way to the sign-in", () => {
  const { handled, answer } = refuse({ accept: NAVIGATION });
  assert.equal(handled, true);
  assert.equal(answer.status, 401);
  assert.equal(answer.type, "html");
  assert.match(answer.body, /<head>[^]*<\/head>\s*<body>[^]*<a [^>]*href="\?sign-in"[^>]*>[^]*<\/body>/);
});

test("the sign-in, a wrong password and every other client get the question for a password", () => {
  [
    { accept: NAVIGATION, query: { "sign-in": "" } },
    { accept: NAVIGATION, authorization: "Basic eA==" },
    { accept: "*/*" },
    {},
  ].forEach((visit) => {
    assert.deepEqual(refuse(visit), { handled: undefined, answer: {} }, JSON.stringify(visit));
  });
});

test("every hook the plugin exports is announced to Etherpad", () => {
  const { parts } = require(path.join(PROJECT_ROOT, "roles/web-app-etherpad/files/javascript/ep_infinito_sso/ep.json"));
  assert.deepEqual(Object.keys(parts[0].hooks).sort(), Object.keys(plugin).sort());
});

test("without guest paths nobody becomes a guest", () => {
  configure(WITHOUT_GUESTS);
  assert.equal(authenticate(request(GATE_PAD)).accepted, undefined);
});

test("a local password is left to Etherpad and may create pads", async () => {
  configure(WITH_GUESTS);
  const pad = { ...CONTAINER_PORT, path: "/p/pad" };
  assert.equal(authenticate(request({ ...pad, authorization: "Basic eA==" })).accepted, undefined);
  const local = request({ ...pad, user: { username: "administrator", is_admin: true } });
  assert.equal(await plugin.authorize("authorize", { req: local }), "create");
});

test("the session ends as soon as it no longer matches the gate", () => {
  configure(WITH_GUESTS);
  const administrator = { username: "boss", is_admin: true, origin: "gate" };
  const guest = { username: "guest", is_admin: false, origin: "guest" };
  const local = { username: "administrator", is_admin: true };
  const cases = [
    ["same person", BOSS, administrator, administrator],
    ["lost the group", { ...BOSS, groups: USERS }, administrator, undefined],
    ["other person", { ...BOSS, username: "biber" }, administrator, undefined],
    ["signed out", GATE_PAD, administrator, undefined],
    ["guest signed in", BOSS, guest, undefined],
    ["guest stays a guest", GATE_PAD, guest, guest],
    ["local administrator behind the gate", GATE_PAD, local, undefined],
    ["local administrator at the container port", CONTAINER_PORT, local, local],
    ["gate session at the container port", CONTAINER_PORT, administrator, undefined],
  ];
  cases.forEach(([label, options, before, after]) => {
    const req = request({ ...options, user: { ...before } });
    plugin.preAuthorize("preAuthorize", { req });
    assert.deepEqual(req.session.user, after, label);
  });
});

function attach() {
  const middleware = { "/": [], "/settings": [], "/pluginfw/installer": [] };
  const register = (name) => ({
    use(fn) {
      middleware[name].push(fn);
      return this;
    },
  });
  const engine = new EventEmitter();
  plugin.socketio("socketio", { io: { ...register("/"), of: register, engine } });
  return { middleware, engine };
}

function connect(namespace, req) {
  const { middleware } = attach();
  const guards = [];
  const socket = { request: req, use: (fn) => guards.push(fn) };
  let connected = 0;
  middleware[namespace].forEach((fn) => {
    fn(socket, () => {
      connected += 1;
    });
  });
  assert.equal(connected, middleware[namespace].length);
  return (event) => {
    let passed = 0;
    guards.forEach((guard) => {
      guard([event], () => {
        passed += 1;
      });
    });
    return passed === guards.length;
  };
}

test("the administration sockets drop changes of plugins and settings", () => {
  configure(WITHOUT_GUESTS);
  const settings = connect("/settings", request(BOSS));
  assert.equal(settings("load"), true);
  assert.equal(settings("saveSettings"), false);
  const installer = connect("/pluginfw/installer", request(BOSS));
  assert.equal(installer("getInstalled"), true);
  assert.equal(installer("install"), false);
  assert.equal(installer("uninstall"), false);
});

test("a socket of a person who lost the group connects without the session", () => {
  configure(WITHOUT_GUESTS);
  ["/", "/settings", "/pluginfw/installer"].forEach((namespace) => {
    const req = request({ ...BOSS, groups: USERS, user: { username: "boss", is_admin: true, origin: "gate" } });
    connect(namespace, req);
    assert.equal(req.session.user, undefined, namespace);
  });
});

test("a socket carries the address the proxy saw", () => {
  configure(WITHOUT_GUESTS);
  ["/", "/settings", "/pluginfw/installer"].forEach((namespace) => {
    const req = { ...request(BIBER), ip: "192.0.2.66" };
    req.headers["x-real-ip"] = "192.0.2.1";
    connect(namespace, req);
    assert.equal(req.ip, "192.0.2.1", namespace);
  });
  const local = { ...request(CONTAINER_PORT), ip: "192.0.2.66" };
  connect("/", local);
  assert.equal(local.ip, "192.0.2.66");
});

test("a connection stays open only while the gate lets its session through", async () => {
  configure(WITH_GUESTS);
  const { engine } = attach();
  const open = (sessionID) => {
    const connection = Object.assign(new EventEmitter(), { request: { sessionID }, closed: false });
    connection.close = () => {
      connection.closed = true;
      connection.emit("close");
    };
    engine.emit("connection", connection);
    return connection;
  };
  const visit = (sessionID, options, user) => {
    const req = { ...request({ ...options, path: "/p/pad", user }), sessionID };
    plugin.preAuthorize("preAuthorize", { req });
  };
  const member = { username: "biber", is_admin: false, origin: "gate" };
  const administrator = { username: "boss", is_admin: true, origin: "gate" };
  const active = open("active");
  const silent = open("silent");
  const degraded = open("degraded");
  const former = open("former");
  visit("former", { ...BOSS, groups: USERS }, administrator);
  const until = Date.now() + 4 * REFRESH_MS;
  while (Date.now() < until) {
    visit("active", BIBER, member);
    visit("degraded", { ...BOSS, groups: USERS }, administrator);
    visit("former", { ...BOSS, groups: USERS }, { ...administrator, is_admin: false });
    await delay(REFRESH_MS / 4);
  }
  assert.deepEqual(
    [active.closed, silent.closed, degraded.closed, former.closed],
    [false, true, true, true],
  );
  active.close();
});

test("a new socket that notices the lost group ends the older sockets of the session", () => {
  configure(WITHOUT_GUESTS);
  const { middleware, engine } = attach();
  const open = (sessionID) => {
    const connection = Object.assign(new EventEmitter(), { request: { sessionID }, closed: false });
    connection.close = () => {
      connection.closed = true;
      connection.emit("close");
    };
    engine.emit("connection", connection);
    return connection;
  };
  ["/", "/settings", "/pluginfw/installer"].forEach((namespace) => {
    const [older, newer, other] = [open("boss"), open("boss"), open("other")];
    const user = { username: "boss", is_admin: true, origin: "gate" };
    const req = { ...request({ ...BOSS, groups: USERS, user }), sessionID: "boss" };
    middleware[namespace].forEach((fn) => fn({ request: req, conn: newer, use: () => {} }, () => {}));
    assert.deepEqual([older.closed, newer.closed, other.closed], [true, false, false], namespace);
    newer.close();
    other.close();
  });
});

test("the name from Keycloak replaces the name a browser sends", () => {
  configure(WITHOUT_GUESTS);
  const join = (message, options) => {
    plugin.handleMessage("handleMessage", { message, socket: { request: request(options) } });
    return message;
  };
  const person = { ...BIBER, name: Buffer.from("Jörg Biber", "utf8").toString("latin1") };
  assert.deepEqual(join({ type: "CLIENT_READY", userInfo: { colorId: "#fff", name: "boss" } }, person), {
    type: "CLIENT_READY",
    userInfo: { colorId: "#fff", name: "Jörg Biber" },
  });
  assert.deepEqual(join({ type: "CLIENT_READY" }, person), {
    type: "CLIENT_READY",
    userInfo: { name: "Jörg Biber" },
  });
  assert.deepEqual(join({ type: "CLIENT_READY", userInfo: { name: "boss" } }, BIBER), {
    type: "CLIENT_READY",
    userInfo: { name: "biber" },
  });
  assert.deepEqual(join({ type: "CLIENT_READY", userInfo: { name: "x" } }, { ...person, secret: "wrong" }), {
    type: "CLIENT_READY",
    userInfo: { name: "x" },
  });
  const rename = () => ({
    type: "COLLABROOM",
    data: { type: "USERINFO_UPDATE", userInfo: { colorId: "#fff", name: "boss" } },
  });
  assert.equal(join(rename(), person).data.userInfo.name, "Jörg Biber");
  assert.equal(join(rename(), GATE_PAD).data.userInfo.name, "boss");
  const change = { type: "COLLABROOM", data: { type: "USER_CHANGES", changeset: "Z:1>0$" } };
  assert.deepEqual(join(structuredClone(change), person), change);
});

test("the start page closes its head and body around the content of Etherpad", () => {
  const block = (hook, content) => {
    const args = { content };
    plugin[hook](hook, args);
    return args.content;
  };
  const page = [
    "<head>",
    block("eejsBlock_indexCustomStyles", '<link href="index.css">'),
    "<nav></nav>",
    block("eejsBlock_indexCustomScripts", '<script src="index.js"></script>'),
  ].join("");
  assert.equal(
    page,
    '<head><link href="index.css"></head><body><nav></nav><script src="index.js"></script></body>',
  );
});

test("only a person from the gate gets the mark that locks the name field", () => {
  const field = '<input type="text" id="myusernameedit" maxlength="128">';
  const render = (user) => {
    const args = { content: field, renderContext: { req: { session: { user } } } };
    plugin.eejsBlock_userlist("eejsBlock_userlist", args);
    return args.content;
  };
  assert.equal(
    render({ username: "biber", is_admin: false, origin: "gate" }),
    '<input type="text" id="myusernameedit" data-infinito-sso-locked maxlength="128">',
  );
  assert.equal(render({ username: "guest", is_admin: false, origin: "guest" }), field);
  assert.equal(render(undefined), field);
});

test("only a person from the gate gets the logout link, with the address escaped", () => {
  configure(WITHOUT_GUESTS);
  const render = (hook, user) => {
    const args = { content: "", renderContext: { req: { session: { user } } } };
    plugin[hook](hook, args);
    return args.content;
  };
  ["eejsBlock_editbarMenuRight", "eejsBlock_indexWrapper"].forEach((hook) => {
    const link = render(hook, { username: "biber", is_admin: false, origin: "gate" });
    assert.ok(link.includes('href="https://logout.example.test/?a=1&#38;b=2"'), link);
    assert.equal(render(hook, { username: "guest", is_admin: false, origin: "guest" }), "");
    assert.equal(render(hook, { username: "administrator", is_admin: true }), "");
    assert.equal(render(hook, undefined), "");
  });
});
