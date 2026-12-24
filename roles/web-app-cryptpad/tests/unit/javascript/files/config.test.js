const test = require("node:test");
const assert = require("node:assert/strict");
const { createPrivateKey, createPublicKey } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const SOURCE = fs.readFileSync(path.join(PROJECT_ROOT, "roles/web-app-cryptpad/files/javascript/config.js"), "utf8");
const ED25519_PRIVATE_KEY = Buffer.from("302e020100300506032b657004220420", "hex");
const EXIT = new Error("process ended");

function fromSeed(seed) {
  const key = Buffer.concat([ED25519_PRIVATE_KEY, seed]);
  const { x } = createPublicKey(createPrivateKey({ key, format: "der", type: "pkcs8" })).export({ format: "jwk" });
  return { publicKey: Buffer.from(x, "base64url") };
}

/**
 * Args:
 *   env: environment of the container.
 *
 * Returns:
 *   The settings CryptPad gets, what was printed, and the exit code when the process ended.
 */
function start(env) {
  const module = { exports: {} };
  const outcome = { messages: [] };
  try {
    vm.runInNewContext(SOURCE, {
      Buffer,
      Uint8Array,
      module,
      require: () => ({ sign: { keyPair: { fromSeed } } }),
      console: { error: (message) => outcome.messages.push(message) },
      process: {
        env,
        exit: (code) => {
          outcome.exitCode = code;
          throw EXIT;
        },
      },
    });
  } catch (error) {
    if (error !== EXIT) throw error;
  }
  return { ...outcome, settings: module.exports };
}

test("the first test key of RFC 8032 gives its public key as the one administrator, and the limit is a number", () => {
  const { settings } = start({
    CRYPTPAD_ADMINISTRATOR_SIGNING_SEED: "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
    CRYPTPAD_MAX_UPLOAD_SIZE: "1024",
  });
  assert.deepEqual(
    [...settings.adminKeys],
    [Buffer.from("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "hex").toString("base64")]
  );
  assert.strictEqual(settings.maxUploadSize, 1024);
});

test("a missing value ends the process and is named, because CryptPad would start with example settings", () => {
  for (const env of [
    { CRYPTPAD_MAX_UPLOAD_SIZE: "1024" },
    { CRYPTPAD_ADMINISTRATOR_SIGNING_SEED: "00".repeat(32) },
  ]) {
    const { exitCode, messages } = start(env);
    assert.equal(exitCode, 1);
    assert.match(messages.join("\n"), /CRYPTPAD_ADMINISTRATOR_SIGNING_SEED.*CRYPTPAD_MAX_UPLOAD_SIZE/);
  }
});
