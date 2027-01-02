const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const SOURCE = fs.readFileSync(
  path.join(PROJECT_ROOT, "roles/web-app-cryptpad/files/javascript/reconcile/administrator.js"),
  "utf8"
);
const ORIGIN = "http://cryptpad.example.test";
const SIGNING_SEED = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60";
const encode = (bytes) => Buffer.from(bytes).toString("base64");

function storedProxy(data) {
  const events = {
    on(event, handler) {
      if (event === "ready") queueMicrotask(handler);
      return events;
    },
  };
  return new Proxy(events, {
    get: (target, name) => (name in data ? data[name] : target[name]),
    set: (_target, name, value) => {
      data[name] = value;
      return true;
    },
  });
}

function deletedProxy() {
  const events = {
    on(event, handler) {
      if (event === "error") queueMicrotask(() => handler({ type: "EDELETED" }));
      return events;
    },
  };
  return events;
}

function silentProxy() {
  const events = { on: () => events };
  return events;
}

const PROXIES = { deleted: deletedProxy, silent: silentProxy };

function driveModules(server) {
  return {
    chainpad: {},
    "chainpad-listmap": {
      create: ({ channel }) => {
        if (!server.drives.has(channel)) server.drives.set(channel, {});
        const data = server.drives.get(channel);
        return {
          proxy: PROXIES[data]?.() ?? storedProxy(data),
          network: {},
          realtime: { onSettle: (done) => done() },
        };
      },
    },
  };
}

function keyModules() {
  return {
    "chainpad-crypto": {
      createEditCryptor2: (_key, seed) => ({ seed: encode(seed) }),
      createEncryptor: () => ({}),
    },
    "tweetnacl/nacl-fast": {
      sign: { keyPair: { fromSeed: (seed) => ({ publicKey: seed, secretKey: seed }) } },
      box: { keyPair: { fromSecretKey: (seed) => ({ publicKey: seed, secretKey: seed }) } },
    },
    "./src/common/common-constants.js": {
      userHashKey: "User_hash",
      tokenKey: "loginToken",
      displayNameKey: "cryptpad.username",
    },
    "./src/common/common-credential.js": {
      deriveFromPassphrase: (name, password, length, done) =>
        done([...crypto.scryptSync(password, name, length)]),
    },
    "./src/common/common-hash.js": {
      getEditHashFromKeys: ({ keys }) => keys.seed,
      getSecrets: (_type, hash) => ({ channel: hash, keys: {} }),
    },
    "./src/common/common-util.js": {
      encodeBase64: encode,
      decodeBase64: (text) => new Uint8Array(Buffer.from(text, "base64")),
    },
  };
}

function rpcModule(server) {
  const commands = {
    ADMIN_DECREE: ([name, [value]]) => {
      assert.equal(name, "RESTRICT_REGISTRATION");
      server.restrictRegistration = value;
    },
    ADD_SSO_DECREE: ([name, [value]]) => {
      assert.equal(name, "PASSWORD_SSO");
      server.sso.password = value;
    },
    CREATE_INVITATION: () => {
      const invitation = `invitation-${server.invitations.size}`;
      server.invitations.add(invitation);
      return invitation;
    },
  };
  return {
    create: (_network, _privateKey, edPublic, done) =>
      done(null, {
        send: (kind, [command, data], answer) => {
          if (server.ignoresOrders) return undefined;
          if (kind !== "ADMIN" || edPublic !== server.adminKey) return answer("FORBIDDEN");
          return answer(null, [commands[command](data)]);
        },
      }),
  };
}

function loginModule(server) {
  return {
    setCustomize() {},
    genkeys: (seed) => encode(seed),
    getBlockUrl: (keys) => `${ORIGIN}/block/${encodeURIComponent(keys)}`,
    writeLoginBlock: ({ blockKeys, oldBlockKeys, content, token, userData }, done) => {
      if (server.restrictRegistration && !server.logins.has(oldBlockKeys) && !server.invitations.delete(token)) {
        return done("E_RESTRICTED");
      }
      server.logins.set(blockKeys, content.User_hash);
      server.knownUsers.set(userData[1], blockKeys);
      return done(null);
    },
    removeLoginBlock: ({ blockKeys }, done) => {
      if (server.secondFactors.has(blockKeys)) return done("NOT_ALLOWED");
      server.logins.delete(blockKeys);
      return done(null);
    },
  };
}

function answer(server, address) {
  const { pathname } = new URL(address);
  if (pathname === "/api/config") {
    const settings = JSON.stringify({ restrictRegistration: server.restrictRegistration, sso: server.sso });
    return { text: async () => `define(function(){\nreturn ${settings};\n});` };
  }
  if (server.blockStatus !== null) return { status: server.blockStatus };
  const block = decodeURIComponent(pathname.replace("/block/", ""));
  if (!server.logins.has(block)) return { status: 404 };
  return { status: server.secondFactors.has(block) ? 401 : 200 };
}

/**
 * Returns:
 *   A CryptPad server that keeps logins, drives and settings and applies the rules the script relies on:
 *   a closed registration takes a new login only with an existing old one or an invitation that is used once,
 *   only the administrator changes settings, and nobody removes a login with a second factor.
 */
function cryptPad() {
  const server = {
    adminKey: encode(Buffer.from(SIGNING_SEED, "hex")),
    logins: new Map(),
    secondFactors: new Set(),
    knownUsers: new Map(),
    drives: new Map(),
    invitations: new Set(),
    restrictRegistration: false,
    sso: false,
    blockStatus: null,
    ignoresOrders: false,
  };
  server.modules = {
    ...driveModules(server),
    ...keyModules(),
    "node:crypto": crypto,
    ws: class {},
    "./src/common/rpc.js": rpcModule(server),
    "./src/common/outer/login-block.js": loginModule(server),
  };
  server.fetch = async (address) => answer(server, address);
  return server;
}

/**
 * Args:
 *   server: fake server of cryptPad().
 *   password: current password of the platform administrator.
 *   seed: administrator_seed of the role.
 *
 * Returns:
 *   What the script printed and the exit code it ended with.
 */
function reconcile(server, password, seed) {
  const wishes = JSON.stringify({ username: "Administrator", password, seed, origin: ORIGIN, timeout_ms: 200 });
  return new Promise((resolve) => {
    let output = "";
    const stream = {
      write: (text, done) => {
        output += text;
        done();
      },
    };
    vm.runInNewContext(SOURCE, {
      Buffer,
      URL,
      fetch: server.fetch,
      setTimeout,
      require: (name) =>
        ({
          "node:crypto": crypto,
          "node:fs": { readFileSync: () => wishes },
          "node:module": { createRequire: () => (inApp) => server.modules[inApp] },
        })[name],
      process: {
        cwd: () => "/cryptpad",
        env: { CRYPTPAD_ADMINISTRATOR_SIGNING_SEED: SIGNING_SEED },
        stdout: stream,
        stderr: stream,
        exit: (code) => resolve({ code, output: output.trim() }),
      },
    });
  });
}

const onlyDrive = (server) => {
  assert.equal(server.drives.size, 1);
  return [...server.drives.values()][0];
};

test("the first run closes the registration and makes one login, the second one changes nothing", async () => {
  const server = cryptPad();
  assert.deepEqual(await reconcile(server, "first", "seed"), { code: 0, output: "CHANGED" });
  assert.equal(server.restrictRegistration, true);
  assert.equal(onlyDrive(server).edPublic, server.adminKey);
  assert.deepEqual([...server.logins.values()], [...server.drives.keys()]);
  assert.equal(server.invitations.size, 0);
  assert.deepEqual(await reconcile(server, "first", "seed"), { code: 0, output: "UNCHANGED" });
});

test("a changed password opens the same drive, ends the old login and signs out the old browsers", async () => {
  const server = cryptPad();
  await reconcile(server, "first", "seed");
  const { edPublic, loginToken } = onlyDrive(server);
  const [oldLogin] = server.logins.keys();
  assert.deepEqual(await reconcile(server, "second", "seed"), { code: 0, output: "CHANGED" });
  assert.equal(onlyDrive(server).edPublic, edPublic);
  assert.notEqual(onlyDrive(server).loginToken, loginToken);
  assert.equal(server.logins.has(oldLogin), false);
  assert.deepEqual([...server.knownUsers], [[edPublic, [...server.logins.keys()][0]]]);
  assert.deepEqual(await reconcile(server, "second", "seed"), { code: 0, output: "UNCHANGED" });
});

test("a run that stopped before it noted the new login is finished by the next one", async () => {
  const server = cryptPad();
  await reconcile(server, "first", "seed");
  const noted = onlyDrive(server).infinito_login_seed;
  const [oldLogin] = server.logins;
  await reconcile(server, "second", "seed");
  onlyDrive(server).infinito_login_seed = noted;
  server.logins.set(...oldLogin);
  assert.deepEqual(await reconcile(server, "second", "seed"), { code: 0, output: "CHANGED" });
  assert.equal(server.logins.size, 1);
  assert.deepEqual(await reconcile(server, "second", "seed"), { code: 0, output: "UNCHANGED" });
});

test("a login somebody removed comes back, although the registration is closed", async () => {
  const server = cryptPad();
  await reconcile(server, "first", "seed");
  server.logins.clear();
  assert.deepEqual(await reconcile(server, "first", "seed"), { code: 0, output: "CHANGED" });
  assert.deepEqual([...server.logins.values()], [...server.drives.keys()]);
});

test("a registration somebody opened and a password somebody made optional are set back", async () => {
  const server = cryptPad();
  await reconcile(server, "first", "seed");
  server.restrictRegistration = false;
  server.sso = { password: 1 };
  assert.deepEqual(await reconcile(server, "first", "seed"), { code: 0, output: "CHANGED" });
  assert.deepEqual([server.restrictRegistration, server.sso.password], [true, 2]);
  assert.deepEqual(await reconcile(server, "first", "seed"), { code: 0, output: "UNCHANGED" });
});

test("a second factor survives: the same password changes nothing, a new one stops before it opens the account", async () => {
  const server = cryptPad();
  await reconcile(server, "first", "seed");
  const logins = [...server.logins];
  server.secondFactors.add(logins[0][0]);
  assert.deepEqual(await reconcile(server, "first", "seed"), { code: 0, output: "UNCHANGED" });
  const { code, output } = await reconcile(server, "second", "seed");
  assert.equal(code, 0);
  assert.match(output, /^BLOCKED: .*second factor/);
  assert.deepEqual([...server.logins], logins);
});

test("a deleted account names the way back, and a new seed gives the same login a new account", async () => {
  const server = cryptPad();
  await reconcile(server, "first", "seed");
  const [deleted] = server.drives.keys();
  server.drives.set(deleted, "deleted");
  const { code, output } = await reconcile(server, "first", "seed");
  assert.equal(code, 0);
  assert.match(output, /^BLOCKED: .*administrator_seed/);
  assert.deepEqual(await reconcile(server, "first", "other seed"), { code: 0, output: "CHANGED" });
  const [[, openedDrive]] = server.logins;
  assert.notEqual(openedDrive, deleted);
  assert.equal(server.drives.get(openedDrive).edPublic, server.adminKey);
});

test("a drive that never opens fails the run, and the next one finishes the work", async () => {
  const server = cryptPad();
  await reconcile(server, "first", "seed");
  const [[channel, drive]] = server.drives;
  server.drives.set(channel, "silent");
  const { code } = await reconcile(server, "second", "seed");
  assert.equal(code, 1);
  server.drives.set(channel, drive);
  assert.deepEqual(await reconcile(server, "second", "seed"), { code: 0, output: "CHANGED" });
});

test("an order without an answer fails the run, and the next one finishes the work", async () => {
  const server = cryptPad();
  server.ignoresOrders = true;
  const { code } = await reconcile(server, "first", "seed");
  assert.equal(code, 1);
  server.ignoresOrders = false;
  assert.deepEqual(await reconcile(server, "first", "seed"), { code: 0, output: "CHANGED" });
  assert.deepEqual(await reconcile(server, "first", "seed"), { code: 0, output: "UNCHANGED" });
});

test("a server in trouble fails the run and is not taken for a missing login", async () => {
  const server = cryptPad();
  await reconcile(server, "first", "seed");
  const logins = [...server.logins];
  server.blockStatus = 502;
  const { code, output } = await reconcile(server, "first", "seed");
  assert.equal(code, 1);
  assert.match(output, /502/);
  assert.deepEqual([...server.logins], logins);
});
