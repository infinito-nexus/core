"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { configuration, forget } = require("../../../../files/javascript/environment");
const { variables } = require("./_variables");

test("a missing or misspelt value stops the start and names the variable", () => {
  assert.throws(() => configuration(variables({ NODERED_CREDENTIAL_SECRET: "" })), /NODERED_CREDENTIAL_SECRET is not set/);
  assert.throws(() => configuration(variables({ NODERED_LOCK_OPEN: "yes" })), /NODERED_LOCK_OPEN is neither/);
  assert.throws(() => configuration(variables({ NODERED_RETRY_MAX_TRIES: "many" })), /NODERED_RETRY_MAX_TRIES is no number/);
});

test("the local account exists only without the platform sign-in", () => {
  assert.equal(configuration(variables()).local, null);
  assert.throws(() => configuration(variables({ NODERED_SSO_ENABLED: "false" })), /NODERED_LOCAL_USERNAME is not set/);
});

test("the mail server is read only when the deployment sends mail", () => {
  assert.equal(configuration(variables()).mail, null);
  assert.throws(() => configuration(variables({ NODERED_MAIL_ENABLED: "true" })), /NODERED_MAIL_HOST is not set/);
});

test("no variable of the role is left for a flow to read", () => {
  const left = variables({ PATH: "/bin" });
  forget(left);
  assert.deepEqual(left, { PATH: "/bin" });
});
