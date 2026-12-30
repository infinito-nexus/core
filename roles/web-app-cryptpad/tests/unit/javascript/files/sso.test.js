const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const SOURCE = fs.readFileSync(path.join(PROJECT_ROOT, "roles/web-app-cryptpad/files/javascript/sso.js"), "utf8");

function settings(env) {
  const module = { exports: {} };
  vm.runInNewContext(SOURCE, { module, process: { env } });
  return module.exports;
}

test("without an issuer CryptPad offers no provider and does not hide its own sign-in", () => {
  const { enabled, enforced, list } = settings({});
  assert.deepEqual([enabled, enforced, list.length], [false, false, 0]);
});

test("with an issuer the one provider is that issuer and the only way in, and the CryptPad password is compulsory", () => {
  const { enabled, enforced, cpPassword, forceCpPassword, list } = settings({
    CRYPTPAD_OIDC_ISSUER: "https://auth.example.test/realms/one",
    CRYPTPAD_OIDC_CLIENT_ID: "client",
    CRYPTPAD_OIDC_CLIENT_SECRET: "hidden",
  });
  assert.deepEqual([enabled, enforced, cpPassword, forceCpPassword, list.length], [true, true, true, true, 1]);
  assert.deepEqual(
    [list[0].url, list[0].client_id, list[0].client_secret],
    ["https://auth.example.test/realms/one", "client", "hidden"]
  );
});