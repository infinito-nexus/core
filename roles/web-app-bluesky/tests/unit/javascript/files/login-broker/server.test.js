const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const SERVER = path.join(PROJECT_ROOT, "roles/web-app-bluesky/files/login-broker/server.js");
const { CHOSEN_LABEL_PATTERN, PDS_HANDLE_LABEL_MAX, PDS_HANDLE_LABEL_MIN } = require(
  path.join(PROJECT_ROOT, "roles/web-app-bluesky/files/login-broker/handle.js")
);
const DOMAIN = "example.test";
const PUBLIC_HOST = "web.bluesky.example.test";
const ADMIN_PASSWORD = "stub-admin-password";
const HANDOFF_COOKIE = "bsky_handoff_done";
const KEY = Buffer.alloc(32, 7);
const ROTATED_KEY = Buffer.alloc(32, 9);

function startPds() {
  const accounts = new Map();
  const calls = { createAccount: 0, createAccountDelayMs: 0, adminUpdatePassword: [], invitesMinted: 0 };
  const hooks = { beforeCreate: () => true, created: () => {}, passwordUpdated: () => {} };
  const reserved = new Set(["administrator", "admin"]);
  const invites = new Set();
  const server = http.createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const url = new URL(req.url, "http://pds");
      const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString("utf8")) : {};
      const send = (status, payload) => {
        res.writeHead(status, { "Content-Type": "application/json" });
        res.end(JSON.stringify(payload));
      };
      const fail = (error, message) => send(400, { error, message });
      const admin = `Basic ${Buffer.from(`admin:${ADMIN_PASSWORD}`).toString("base64")}`;
      if (url.pathname === "/xrpc/com.atproto.server.createInviteCode") {
        if (req.headers.authorization !== admin) return send(401, { error: "AuthMissing" });
        if (body.useCount !== 1) return fail("InvalidRequest", "the broker mints one-use codes only");
        calls.invitesMinted += 1;
        const code = `invite-${calls.invitesMinted}`;
        invites.add(code);
        return send(200, { code });
      }
      if (url.pathname === "/xrpc/com.atproto.server.createAccount") {
        calls.createAccount += 1;
        if (!hooks.beforeCreate()) return req.socket.destroy();
        if (!invites.has(body.inviteCode)) return fail("InvalidInviteCode", "No invite code provided");
        const front = body.handle.slice(0, -(DOMAIN.length + 1));
        if (front.length > 18) return fail("InvalidHandle", "Handle too long");
        if (reserved.has(front)) return fail("HandleNotAvailable", "Reserved handle");
        for (const account of accounts.values()) {
          if (account.handle === body.handle) return fail("HandleNotAvailable", "Handle already taken");
          if (account.email === body.email) return fail("InvalidRequest", "Email already taken");
        }
        const did = `did:plc:${front}`;
        invites.delete(body.inviteCode);
        accounts.set(did, { handle: body.handle, email: body.email, password: body.password });
        hooks.created();
        return setTimeout(() => send(200, { did, handle: body.handle }), calls.createAccountDelayMs);
      }
      if (url.pathname === "/xrpc/com.atproto.server.createSession") {
        for (const [did, account] of accounts) {
          const matches = [did, account.handle, account.email].includes(body.identifier);
          if (matches && account.password === body.password) {
            return send(200, { did, handle: account.handle, accessJwt: "a", refreshJwt: "r" });
          }
        }
        return send(401, { error: "AuthenticationRequired", message: "Invalid identifier or password" });
      }
      if (url.pathname === "/xrpc/com.atproto.admin.updateAccountPassword") {
        if (req.headers.authorization !== admin) return send(401, { error: "AuthMissing" });
        calls.adminUpdatePassword.push(body.did);
        if (accounts.has(body.did)) accounts.get(body.did).password = body.password;
        hooks.passwordUpdated();
        return send(200, {});
      }
      return send(404, { error: "NotFound" });
    });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, accounts, calls, hooks, port: server.address().port }));
  });
}

function freePort() {
  return new Promise((resolve) => {
    const probe = http.createServer().listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

function tempStorePath() {
  return path.join(fs.mkdtempSync(path.join(os.tmpdir(), "broker-server-")), "accounts.json");
}

function encryptionKey(key) {
  return `base64:${key.toString("base64")}`;
}

async function spawnBroker(env) {
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], {
    env: {
      PATH: process.env.PATH,
      BROKER_PORT: String(port),
      PDS_HANDLE_DOMAIN: DOMAIN,
      SITE_TITLE: "Bluesky",
      OIDC_NAME_CLAIM: "name",
      ...env,
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let stderr = "";
  child.stderr.on("data", (chunk) => {
    stderr += chunk;
  });
  await new Promise((resolve, reject) => {
    child.stdout.on("data", (chunk) => {
      if (chunk.toString().includes("listening")) resolve();
    });
    child.on("exit", (code) => reject(new Error(`broker exited with ${code}: ${stderr}`)));
  });
  return { child, port };
}

function startBroker(pdsPort, storePath, key) {
  return spawnBroker({
    SOCIAL_APP_URL: "http://127.0.0.1:9",
    PDS_URL: "https://api.bluesky.example.test",
    PDS_INTERNAL_URL: `http://127.0.0.1:${pdsPort}`,
    PDS_ADMIN_PASSWORD: ADMIN_PASSWORD,
    BLUESKY_BRIDGE_ENCRYPTION_KEY: encryptionKey(key),
    BROKER_STORE_PATH: storePath,
  });
}

function startProxyBroker(socialAppPort) {
  return spawnBroker({
    SOCIAL_APP_URL: `http://127.0.0.1:${socialAppPort}`,
    PDS_URL: "http://127.0.0.1:9",
    PDS_ADMIN_PASSWORD: ADMIN_PASSWORD,
    BLUESKY_BRIDGE_ENCRYPTION_KEY: encryptionKey(KEY),
    BROKER_STORE_PATH: tempStorePath(),
  });
}

function stopBroker(broker) {
  return new Promise((resolve) => {
    broker.child.removeAllListeners("exit");
    broker.child.once("exit", resolve);
    broker.child.kill();
  });
}

function request(broker, { method = "GET", requestPath = "/", user, email, origin, form, headers: extra }) {
  const headers = { Host: PUBLIC_HOST, "X-Forwarded-Host": PUBLIC_HOST, ...extra };
  if (user) headers["X-Forwarded-Preferred-Username"] = user;
  if (email) headers["X-Forwarded-Email"] = email;
  if (origin) headers.Origin = origin;
  const body = form ? new URLSearchParams(form).toString() : null;
  if (body) {
    headers["Content-Type"] = "application/x-www-form-urlencoded";
    headers["Content-Length"] = Buffer.byteLength(body);
  }
  return new Promise((resolve, reject) => {
    const req = http.request({ host: "127.0.0.1", port: broker.port, method, path: requestPath, headers }, (res) => {
      const chunks = [];
      res.on("data", (c) => chunks.push(c));
      res.on("end", () => resolve({ status: res.statusCode, body: Buffer.concat(chunks).toString("utf8") }));
    });
    req.on("error", reject);
    if (body) req.write(body);
    req.end();
  });
}

async function startUpstream() {
  const received = [];
  const server = http.createServer((req, res) => {
    received.push({ url: req.url, headers: req.headers });
    res.writeHead(200, { "Content-Type": "text/plain" });
    res.end("social-app");
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return { server, port: server.address().port, received };
}

function formFields(html) {
  const fields = {};
  for (const tag of html.match(/<input\b[^>]*>/g) || []) {
    const name = tag.match(/\bname="([^"]*)"/);
    const value = tag.match(/\bvalue="([^"]*)"/);
    if (name) fields[name[1]] = value ? value[1] : "";
  }
  return fields;
}

async function handleForm(identity) {
  const page = await request(broker, identity);
  assert.equal(page.status, 200);
  return formFields(page.body);
}

function submitHandle(identity, origin, form) {
  return request(broker, Object.assign({ method: "POST", requestPath: "/sso/handle", origin, form }, identity));
}

const ORIGIN = `https://${PUBLIC_HOST}`;
let pds;
let storePath;
let broker;

test.before(async () => {
  pds = await startPds();
  storePath = tempStorePath();
  broker = await startBroker(pds.port, storePath, KEY);
});

test.after(async () => {
  await stopBroker(broker);
  pds.server.close();
});

test("a short username gets a handle without prefix", async () => {
  const res = await request(broker, { user: "biber", email: "biber@example.test" });
  assert.equal(res.status, 200);
  assert.match(res.body, /BSKY_STORAGE/);
  assert.equal(pds.accounts.get("did:plc:biber").handle, `biber.${DOMAIN}`);
});

test("the handoff never sends the browser to another origin", async () => {
  for (const requestPath of ["//x//example.org/y", "/.//example.org/y"]) {
    const res = await request(broker, { user: "biber", email: "biber@example.test", requestPath });
    assert.match(res.body, /window\.location\.replace\("\/example\.org\/y"\)/);
  }
});

test("a reserved username falls back to the i8- prefix", async () => {
  const res = await request(broker, { user: "administrator", email: "admin@example.test" });
  assert.equal(res.status, 200);
  assert.equal(pds.accounts.get("did:plc:i8-administrator").handle, `i8-administrator.${DOMAIN}`);
});

test("a username over 18 characters gets the handle form and no account", async () => {
  const before = pds.calls.createAccount;
  const res = await request(broker, { user: "kevinveenbirkenbach", email: "kevin@example.test" });
  assert.equal(res.status, 200);
  assert.match(res.body, /Choose your Bluesky handle/);
  assert.equal(pds.calls.createAccount, before);
});

test("the handle form suggests a handle, previews it and states the rules the server checks", async () => {
  const page = await request(broker, { user: "kevin.veen.birkenbach", email: "kvb@example.test" });
  assert.equal(page.status, 200);
  assert.doesNotMatch(page.body, /content="no-referrer"/);
  assert.match(page.body, /<label for="handle">/);
  const input = page.body.match(/<input\b[^>]*\bid="handle"[^>]*>/)[0];
  assert.match(input, /\bvalue="kevin-v-birkenbach"/);
  assert.match(input, new RegExp(`\\bminlength="${PDS_HANDLE_LABEL_MIN}"`));
  assert.match(input, new RegExp(`\\bmaxlength="${PDS_HANDLE_LABEL_MAX}"`));
  assert.ok(input.includes(`pattern="${CHOSEN_LABEL_PATTERN}"`));
  assert.match(page.body, new RegExp(`>@kevin-v-birkenbach\\.${DOMAIN.replace(".", "\\.")}</output>`));
  assert.ok(formFields(page.body).token);
});

test("a form submitted from the dashboard iframe with Origin null creates the chosen handle", async () => {
  const identity = { user: "kevin.veen.birkenbach", email: "kvb@example.test" };
  const fields = await handleForm(identity);
  const res = await submitHandle(identity, "null", Object.assign(fields, { handle: "kevin-v-birkenbach" }));
  assert.equal(res.status, 200, res.body);
  assert.match(res.body, /BSKY_STORAGE/);
  assert.equal(pds.accounts.get("did:plc:kevin-v-birkenbach").handle, `kevin-v-birkenbach.${DOMAIN}`);
});

test("a cross-site submission is refused, with or without a token", async () => {
  const victim = { user: "victim.with.a.long.name", email: "victim@example.test" };
  const fields = await handleForm(victim);
  const choice = { handle: "evil-choice" };
  const foreign = await submitHandle(victim, "https://evil.example", Object.assign({}, fields, choice));
  assert.equal(foreign.status, 403);
  const sandboxed = await submitHandle(victim, "null", choice);
  assert.equal(sandboxed.status, 403);
  const sameOriginWithoutToken = await submitHandle(victim, ORIGIN, choice);
  assert.equal(sameOriginWithoutToken.status, 403);
  const otherUser = await handleForm({ user: "attacker.with.a.long.name", email: "attacker@example.test" });
  const borrowed = await submitHandle(victim, "null", Object.assign({}, choice, { token: otherUser.token }));
  assert.equal(borrowed.status, 403);
  const forged = await submitHandle(victim, "null", Object.assign({}, choice, { token: `${Math.floor(Date.now() / 1000)}.forged` }));
  assert.equal(forged.status, 403);
  assert.equal(pds.accounts.has("did:plc:evil-choice"), false);
});

test("the handle form refuses a cross-origin or malformed submission", async () => {
  const identity = { user: "kevinveenbirkenbach", email: "kevin@example.test" };
  const fields = await handleForm(identity);
  const noOrigin = await submitHandle(identity, undefined, { handle: "kevin-veen" });
  assert.equal(noOrigin.status, 403);
  const foreign = await submitHandle(identity, "https://evil.example", { handle: "kevin-veen" });
  assert.equal(foreign.status, 403);
  const noHyphen = await submitHandle(identity, ORIGIN, Object.assign({}, fields, { handle: "kevinveen" }));
  assert.equal(noHyphen.status, 400);
  assert.match(noHyphen.body, /hyphen/);
  assert.match(noHyphen.body, /aria-invalid="true"/);
  assert.ok(formFields(noHyphen.body).token);
  const prefixed = await submitHandle(identity, ORIGIN, Object.assign({}, fields, { handle: "i8-kevin" }));
  assert.equal(prefixed.status, 400);
});

test("an origin with a port still matches the proxied host", async () => {
  const identity = { user: "kevinveenbirkenbach", email: "kevin@example.test" };
  const fields = await handleForm(identity);
  const res = await submitHandle(identity, `${ORIGIN}:8443`, Object.assign(fields, { handle: "kevin-veen" }));
  assert.equal(res.status, 200);
  assert.match(res.body, /BSKY_STORAGE/);
  assert.equal(pds.accounts.get("did:plc:kevin-veen").handle, `kevin-veen.${DOMAIN}`);
});

test("a chosen handle another user holds is offered again, not taken over", async () => {
  const identity = { user: "anotherverylongusername", email: "other@example.test" };
  const fields = await handleForm(identity);
  const res = await submitHandle(identity, ORIGIN, Object.assign(fields, { handle: "kevin-veen" }));
  assert.equal(res.status, 409);
  assert.match(res.body, /already taken/);
  assert.ok(formFields(res.body).token);
  assert.equal(pds.calls.adminUpdatePassword.includes("did:plc:kevin-veen"), false);
});

test("a derived handle whose name another user chose is never taken over", async () => {
  const res = await request(broker, { user: "kevin.veen", email: "kv@example.test" });
  assert.equal(res.status, 409);
  assert.equal(pds.calls.adminUpdatePassword.includes("did:plc:kevin-veen"), false);
});

test("an account renamed to a colleague's handle stays with its holder", async () => {
  assert.equal((await request(broker, { user: "mallory", email: "mallory@example.test" })).status, 200);
  pds.accounts.get("did:plc:mallory").handle = `alice.${DOMAIN}`;
  const resets = pds.calls.adminUpdatePassword.length;

  const colleague = await request(broker, { user: "alice", email: "alice@example.test" });
  assert.equal(colleague.status, 409);
  assert.doesNotMatch(colleague.body, /did:plc:mallory/);
  assert.equal(pds.calls.adminUpdatePassword.length, resets);

  const holder = await request(broker, { user: "mallory", email: "mallory@example.test" });
  assert.equal(holder.status, 200);
  assert.match(holder.body, /did:plc:mallory/);
});

test("the account the deploy made with the admin password is adopted", async () => {
  pds.accounts.set("did:plc:native", { handle: `native.${DOMAIN}`, email: "native@example.test", password: ADMIN_PASSWORD });
  const res = await request(broker, { user: "native", email: "native@example.test" });
  assert.equal(res.status, 200);
  assert.match(res.body, /did:plc:native/);
  assert.notEqual(pds.accounts.get("did:plc:native").password, ADMIN_PASSWORD);
});

/**
 * Stop the broker after the PDS did its part and before the broker can save the outcome.
 *
 * @param {string} step hook of the PDS stub that marks the finished part
 * @param {function(): Promise<object>} visit the sign-in to interrupt
 */
async function interruptAfter(step, visit) {
  const folder = path.dirname(storePath);
  const away = `${folder}.away`;
  const undisturbed = pds.hooks[step];
  pds.hooks[step] = () => fs.renameSync(folder, away);
  await visit();
  pds.hooks[step] = undisturbed;
  await stopBroker(broker);
  fs.renameSync(away, folder);
  broker = await startBroker(pds.port, storePath, KEY);
}

test("a first sign-in stopped between the answer of the PDS and the save is finished by the next one", async () => {
  const identity = { user: "olivia", email: "olivia@example.test" };
  await interruptAfter("created", () => request(broker, identity));
  const created = pds.calls.createAccount;
  const resets = pds.calls.adminUpdatePassword.length;

  const next = await request(broker, identity);
  assert.equal(next.status, 200, next.body);
  assert.match(next.body, /did:plc:olivia/);
  assert.equal(pds.calls.createAccount, created);
  assert.equal(pds.calls.adminUpdatePassword.length, resets);
});

test("an interrupted choice of a handle is finished without the form", async () => {
  const identity = { user: "oliver.with.a.long.name", email: "oliver@example.test" };
  const fields = await handleForm(identity);
  await interruptAfter("created", () => submitHandle(identity, ORIGIN, Object.assign(fields, { handle: "oliver-long" })));

  const next = await request(broker, identity);
  assert.equal(next.status, 200);
  assert.match(next.body, /did:plc:oliver-long/);
});

test("an interrupted adoption of the account the deploy made is finished by the next sign-in", async () => {
  pds.accounts.set("did:plc:seeded", { handle: `seeded.${DOMAIN}`, email: "seeded@example.test", password: ADMIN_PASSWORD });
  const identity = { user: "seeded", email: "seeded@example.test" };
  await interruptAfter("passwordUpdated", () => request(broker, identity));

  const next = await request(broker, identity);
  assert.equal(next.status, 200, next.body);
  assert.match(next.body, /did:plc:seeded/);
});

test("an interrupted first sign-in never takes over the account somebody else made under the handle", async () => {
  const identity = { user: "oscar", email: "oscar@example.test" };
  pds.hooks.beforeCreate = () => false;
  assert.equal((await request(broker, identity)).status, 500);
  pds.hooks.beforeCreate = () => true;
  pds.accounts.set("did:plc:squatter", { handle: `oscar.${DOMAIN}`, email: "squatter@example.test", password: "x" });

  const next = await request(broker, identity);
  assert.equal(next.status, 409);
  assert.doesNotMatch(next.body, /did:plc:squatter/);
  assert.equal(pds.accounts.get("did:plc:squatter").password, "x");
});

test("an e-mail address a legacy kc- account holds is reported, not retried", async () => {
  pds.accounts.set("did:plc:legacy", { handle: `kc-legacy.${DOMAIN}`, email: "legacy@example.test", password: "x" });
  const res = await request(broker, { user: "legacy", email: "legacy@example.test" });
  assert.equal(res.status, 409);
  assert.match(res.body, /legacy kc- account/);
});

test("concurrent first visits create one account", async () => {
  const before = pds.calls.createAccount;
  pds.calls.createAccountDelayMs = 200;
  const visits = await Promise.all([
    request(broker, { user: "mapache", email: "mapache@example.test" }),
    request(broker, { user: "mapache", email: "mapache@example.test" }),
  ]);
  pds.calls.createAccountDelayMs = 0;
  assert.deepEqual(visits.map((v) => v.status), [200, 200]);
  assert.equal(pds.calls.createAccount, before + 1);
});

test("a broker restart keeps every account", async () => {
  await stopBroker(broker);
  broker = await startBroker(pds.port, storePath, KEY);
  const before = pds.calls.createAccount;
  for (const [user, email] of [["biber", "biber@example.test"], ["kevinveenbirkenbach", "kevin@example.test"]]) {
    const res = await request(broker, { user, email });
    assert.equal(res.status, 200);
    assert.match(res.body, /BSKY_STORAGE/);
  }
  assert.equal(pds.calls.createAccount, before);
});

test("an account the PDS lost is provisioned again", async () => {
  pds.accounts.delete("did:plc:biber");
  const res = await request(broker, { user: "biber", email: "biber@example.test" });
  assert.equal(res.status, 200);
  assert.match(res.body, /BSKY_STORAGE/);
  assert.ok(pds.accounts.has("did:plc:biber"));
});

test("a password the PDS no longer accepts is reset in place", async () => {
  pds.accounts.get("did:plc:i8-administrator").password = "changed-elsewhere";
  const before = pds.calls.createAccount;
  const res = await request(broker, { user: "administrator", email: "admin@example.test" });
  assert.equal(res.status, 200);
  assert.equal(pds.calls.createAccount, before);
  assert.ok(pds.calls.adminUpdatePassword.includes("did:plc:i8-administrator"));
});

test("the login broker in front of social-app", async (t) => {
  const upstream = await startUpstream();
  const proxy = await startProxyBroker(upstream.port);
  t.after(async () => {
    await stopBroker(proxy);
    upstream.server.close();
  });

  await t.test("drops X-Forwarded-Access-Token before it proxies to social-app", async () => {
    const response = await request(proxy, {
      requestPath: "/profile?tab=posts",
      headers: { Cookie: `${HANDOFF_COOKIE}=1`, "X-Forwarded-Access-Token": "header.payload.signature" },
    });

    assert.equal(response.status, 200);
    assert.equal(response.body, "social-app");
    const forwarded = upstream.received.at(-1);
    assert.equal(forwarded.url, "/profile?tab=posts");
    assert.equal("x-forwarded-access-token" in forwarded.headers, false);
  });

  await t.test("keeps the forwarded identity and points Host at social-app", async () => {
    await request(proxy, {
      headers: {
        Cookie: `${HANDOFF_COOKIE}=1`,
        "X-Forwarded-Access-Token": "header.payload.signature",
        "X-Forwarded-User": "biber",
        "X-Forwarded-Email": "biber@example.org",
      },
    });

    const forwarded = upstream.received.at(-1);
    assert.equal(forwarded.headers["x-forwarded-user"], "biber");
    assert.equal(forwarded.headers["x-forwarded-email"], "biber@example.org");
    assert.equal(forwarded.headers.host, `127.0.0.1:${upstream.port}`);
  });

  await t.test("refuses a handoff without a forwarded user and proxies nothing", async () => {
    const before = upstream.received.length;

    const response = await request(proxy, {
      headers: { "X-Forwarded-Access-Token": "header.payload.signature" },
    });

    assert.equal(response.status, 401);
    assert.match(response.body, /Missing X-Forwarded-Preferred-Username/);
    assert.equal(upstream.received.length, before);
  });
});

test("an X-Forwarded-User without the preferred username is refused and provisions nothing", async () => {
  const before = pds.calls.createAccount;
  const res = await request(broker, {
    headers: { "X-Forwarded-User": "administrator@example.test", "X-Forwarded-Email": "administrator@example.test" },
  });
  assert.equal(res.status, 401);
  assert.match(res.body, /Missing X-Forwarded-Preferred-Username/);
  assert.equal(pds.calls.createAccount, before);
});

test("a rotated encryption key resets the stored password in place and re-encrypts it", async () => {
  await stopBroker(broker);
  broker = await startBroker(pds.port, storePath, ROTATED_KEY);
  const accounts = pds.calls.createAccount;
  const resets = pds.calls.adminUpdatePassword.length;
  const res = await request(broker, { user: "mapache", email: "mapache@example.test" });
  assert.equal(res.status, 200);
  assert.match(res.body, /BSKY_STORAGE/);
  assert.equal(pds.calls.createAccount, accounts);
  assert.deepEqual(pds.calls.adminUpdatePassword.slice(resets), ["did:plc:mapache"]);
  const again = await request(broker, { user: "mapache", email: "mapache@example.test" });
  assert.equal(again.status, 200);
  assert.equal(pds.calls.adminUpdatePassword.length, resets + 1);
});
