/**
 * Stdin, as JSON:
 *   username, password: login of the local administrator.
 *   seed: source of the account's encryption keys, which outlive a changed password.
 *   origin: address of the server inside its container.
 *   timeout_ms: limit for the whole run.
 *
 * Env:
 *   CRYPTPAD_ADMINISTRATOR_SIGNING_SEED: source of the key the server knows as its administrator, from the container.
 *
 * Output:
 *   CHANGED, UNCHANGED, or BLOCKED with the step a person has to take first. Any other end is an error worth a retry.
 */

const { createHash, randomInt } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { createRequire } = require("node:module");

const appRequire = createRequire(`${process.cwd()}/`);
const ChainPad = appRequire("chainpad");
const Listmap = appRequire("chainpad-listmap");
const Crypto = appRequire("chainpad-crypto");
const Nacl = appRequire("tweetnacl/nacl-fast");
const WebSocketClient = appRequire("ws");
const Constants = appRequire("./src/common/common-constants.js");
const Cred = appRequire("./src/common/common-credential.js");
const Hash = appRequire("./src/common/common-hash.js");
const Rpc = appRequire("./src/common/rpc.js");
const Util = appRequire("./src/common/common-util.js");
const Block = appRequire("./src/common/outer/login-block.js");

const DERIVED_BYTES = 192;
const LOGIN_SEED_OFFSET = 98;
const DRIVE_SEED_BYTES = 18;
const BOX_SEED_BYTES = 32;
const DRIVE_VERSION = 11;
const SESSION_TOKEN_LIMIT = 2 ** 47;
const LOGIN_RECORD = "infinito_login_seed";
const FORCED_PASSWORD = 2;
const LOGIN_STATES = { 200: "open", 401: "second factor", 404: "missing" };

const { username: name, password, seed: accountSeed, origin, timeout_ms } = JSON.parse(readFileSync(0, "utf8"));
const username = name.toLowerCase();
const signingSeed = process.env.CRYPTPAD_ADMINISTRATOR_SIGNING_SEED;
const websocketURL = `${origin.replace(/^http/, "ws")}/cryptpad_websocket`;

globalThis.WebSocket = WebSocketClient;
Block.setCustomize({ ApiConfig: { httpUnsafeOrigin: origin, websocketPath: websocketURL } });

class PersonNeeded extends Error {}

function call(method, ...parameters) {
  return new Promise((resolve, reject) => {
    method(...parameters, (error, result) => (error ? reject(error) : resolve(result)));
  });
}

function accountBytes(purpose, length) {
  const digest = createHash("sha512").update(`${purpose}:${accountSeed}`).digest();
  return new Uint8Array(digest.subarray(0, length));
}

function deriveAccount() {
  const signing = Nacl.sign.keyPair.fromSeed(new Uint8Array(Buffer.from(signingSeed, "hex")));
  const box = Nacl.box.keyPair.fromSecretKey(accountBytes("box", BOX_SEED_BYTES));
  return {
    userHash: Hash.getEditHashFromKeys({
      version: 2,
      type: "drive",
      keys: Crypto.createEditCryptor2(undefined, accountBytes("drive", DRIVE_SEED_BYTES)),
    }),
    edPublic: Util.encodeBase64(signing.publicKey),
    edPrivate: Util.encodeBase64(signing.secretKey),
    curvePublic: Util.encodeBase64(box.publicKey),
    curvePrivate: Util.encodeBase64(box.secretKey),
  };
}

function deriveLoginSeed() {
  return new Promise((resolve) => {
    Cred.deriveFromPassphrase(username, password, DERIVED_BYTES, (bytes) => {
      resolve(Util.encodeBase64(new Uint8Array(bytes.slice(LOGIN_SEED_OFFSET, DERIVED_BYTES))));
    });
  });
}

async function readLoginState(blockKeys) {
  const { status } = await fetch(Block.getBlockUrl(blockKeys));
  if (!(status in LOGIN_STATES)) {
    throw new Error(`the login block answers ${status}`);
  }
  return LOGIN_STATES[status];
}

async function readServerSettings() {
  const response = await fetch(`${origin}/api/config`);
  const body = await response.text();
  return JSON.parse(body.slice(body.indexOf("return {") + "return ".length, body.lastIndexOf("};") + 1));
}

function driveError(type) {
  return type === "EDELETED"
    ? new PersonNeeded(
        "The local administrator was deleted or got another password inside CryptPad. Give administrator_seed a new value, and the next deployment makes a new account."
      )
    : new Error(`the drive answers ${type}`);
}

function openDrive({ userHash, edPublic }) {
  const secret = Hash.getSecrets("drive", userHash);
  return new Promise((resolve, reject) => {
    const drive = Listmap.create({
      websocketURL,
      channel: secret.channel,
      data: {},
      validateKey: secret.keys.validateKey,
      crypto: Crypto.createEncryptor(secret.keys),
      logLevel: 1,
      classic: true,
      ChainPad,
      owners: [edPublic],
    });
    drive.proxy
      .on("ready", () => resolve(drive))
      .on("error", ({ type }) => reject(driveError(type)));
  });
}

async function save(drive, values) {
  Object.assign(drive.proxy, values);
  await new Promise((resolve) => setTimeout(resolve, 0));
  await new Promise((resolve) => drive.realtime.onSettle(resolve));
}

async function openAdministration({ network }, { edPublic, edPrivate }) {
  const { send } = await call(Rpc.create, network, edPrivate, edPublic);
  return (command, data) => call(send, "ADMIN", [command, data]);
}

async function convergeServer(administrate) {
  const { restrictRegistration, sso } = await readServerSettings();
  if (!restrictRegistration) {
    await administrate("ADMIN_DECREE", ["RESTRICT_REGISTRATION", [true]]);
  }
  const isPasswordOptional = Boolean(sso) && sso.password !== FORCED_PASSWORD;
  if (isPasswordOptional) {
    await administrate("ADD_SSO_DECREE", ["PASSWORD_SSO", [FORCED_PASSWORD]]);
  }
  return !restrictRegistration || isPasswordOptional;
}

async function convergeAccount(drive, { edPublic, edPrivate, curvePublic, curvePrivate }) {
  if (drive.proxy.edPublic === edPublic) {
    return false;
  }
  await save(drive, {
    edPublic,
    edPrivate,
    curvePublic,
    curvePrivate,
    login_name: username,
    [Constants.displayNameKey]: username,
    version: DRIVE_VERSION,
  });
  return true;
}

async function convergeLogin(drive, administrate, { userHash, edPublic }) {
  const loginSeed = await deriveLoginSeed();
  const recordedSeed = drive.proxy[LOGIN_RECORD];
  const blockKeys = Block.genkeys(Util.decodeBase64(loginSeed));
  const state = await readLoginState(blockKeys);
  if (recordedSeed === loginSeed && state !== "missing") {
    return false;
  }

  const oldBlockKeys = Block.genkeys(Util.decodeBase64(recordedSeed ?? loginSeed));
  const oldState = await readLoginState(oldBlockKeys);
  if ([state, oldState].includes("second factor")) {
    throw new PersonNeeded(
      "The local administrator uses a second factor, and a new password would open the account without it. Sign in with the old password, switch the second factor off, and deploy again."
    );
  }

  const [token] = oldState === "open" ? [] : await administrate("CREATE_INVITATION", { alias: username });
  await call(Block.writeLoginBlock, {
    pw: true,
    blockKeys,
    oldBlockKeys: oldState === "open" ? oldBlockKeys : undefined,
    token,
    content: { [Constants.userHashKey]: userHash, edPublic },
    userData: [username, edPublic],
  });
  if (recordedSeed !== undefined && recordedSeed !== loginSeed && oldState === "open") {
    await call(Block.removeLoginBlock, { reason: "PASSWORD_CHANGE", blockKeys: oldBlockKeys, edPublic });
  }
  await save(drive, { [LOGIN_RECORD]: loginSeed, [Constants.tokenKey]: randomInt(SESSION_TOKEN_LIMIT) });
  return true;
}

async function reconcile() {
  const account = deriveAccount();
  const drive = await openDrive(account);
  const administrate = await openAdministration(drive, account);
  const changes = [
    await convergeServer(administrate),
    await convergeAccount(drive, account),
    await convergeLogin(drive, administrate, account),
  ];
  return changes.includes(true) ? "CHANGED" : "UNCHANGED";
}

function deadline() {
  return new Promise((_resolve, reject) => {
    setTimeout(() => reject(new Error("the server did not answer in time")), timeout_ms);
  });
}

Promise.race([reconcile(), deadline()])
  .catch((error) => {
    if (error instanceof PersonNeeded) {
      return `BLOCKED: ${error.message}`;
    }
    throw error;
  })
  .then(
    (outcome) => {
      process.stdout.write(`${outcome}\n`, () => process.exit(0));
    },
    (error) => {
      process.stderr.write(`${error instanceof Error ? error.stack : error}\n`, () => process.exit(1));
    }
  );
