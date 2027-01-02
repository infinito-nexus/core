"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const test = require("node:test");

const { createIdentity, deployHeader, HEADER } = require("../../../../files/javascript/identity");

const SECRET = "between-proxy-and-app";
const groups = { administrator: "/roles/x/administrator", editor: "/roles/x/editor", viewer: "/roles/x/viewer" };
const behindProxy = (open) => createIdentity({ secret: SECRET, groups, open, local: null });
const alone = (open) => createIdentity({ secret: SECRET, groups, open, local: { username: "admin", password: "a:b" } });

function visit(identity, { path = "/", headers = {} } = {}) {
  const request = { path, headers };
  const answer = { headers: {}, status: null, passed: false };
  const response = {
    set: (name, value) => {
      answer.headers[name] = value;
    },
    status: (code) => {
      answer.status = code;
      return response;
    },
    type: () => response,
    send: () => response,
  };
  identity.guard(request, response, () => {
    answer.passed = true;
  });
  return { ...answer, person: request.person };
}

test("the group decides what a person may do", () => {
  const { fromHeader } = behindProxy(true);
  assert.ok(fromHeader(`${SECRET}|/roles/x/editor|biber`).permissions.includes("flows.write"));
  assert.deepEqual(fromHeader(`${SECRET}|/roles/x/viewer|biber`).permissions, ["read"]);
  assert.deepEqual(fromHeader(`${SECRET}|/roles/x/viewer,/roles/x/administrator|biber`).permissions, ["*"]);
});

test("a closed lock leaves every person with reading only", () => {
  const { fromHeader } = behindProxy(false);
  assert.deepEqual(fromHeader(`${SECRET}|/roles/x/administrator|biber`).permissions, ["read"]);
  assert.deepEqual(fromHeader(`${SECRET}|/roles/x/editor|biber`).permissions, ["read"]);
});

test("nobody gets in without the secret, a role or a name", () => {
  const { fromHeader } = behindProxy(true);
  const refused = [undefined, "", "biber", "wrong|/roles/x/editor|biber", `${SECRET}|/roles/y/editor|biber`, `${SECRET}||biber`, `${SECRET}|/roles/x/editor|`, SECRET];
  refused.forEach((value) => assert.equal(fromHeader(value), null, String(value)));
});

test("a name with separators brings no group", () => {
  assert.equal(behindProxy(true).fromHeader(`${SECRET}|/users|biber|/roles/x/administrator|x`), null);
});

test("no person passes for the deploy, whatever their group or name is", () => {
  const { fromHeader } = behindProxy(false);
  assert.deepEqual(fromHeader(deployHeader(SECRET)[HEADER]).permissions, ["*"]);
  assert.equal(fromHeader(`${SECRET}|deploy|deploy`), null);
  assert.equal(fromHeader(deployHeader("another")[HEADER]), null);
});

test("the page asks for a sign-in, a notice does not", () => {
  const identity = behindProxy(true);
  assert.equal(visit(identity).status, 401);
  assert.equal(visit(identity, { path: "/runs.json" }).status, 401);
  assert.equal(visit(identity, { path: "/hooks/a-b" }).passed, true);
  assert.equal(visit(identity, { path: "/hooks/a-b/../../runs.json" }).status, 401);
  assert.equal(visit(identity, { headers: { "x-remote-user": `${SECRET}|/roles/x/viewer|biber` } }).person.username, "biber");
});

test("without the platform sign-in only the local account gets in", async () => {
  const identity = alone(true);
  const basic = (text) => ({ authorization: `Basic ${Buffer.from(text).toString("base64")}` });
  const runs = "/runs.json";
  assert.equal(visit(identity, { path: runs, headers: basic("admin:a:b") }).person.username, "admin");
  assert.equal(visit(identity, { path: runs, headers: basic("admin:wrong") }).status, 401);
  assert.match(visit(identity, { path: runs }).headers["WWW-Authenticate"], /^Basic /);
  assert.equal(visit(identity).passed, true);
  assert.equal((await identity.adminAuth.authenticate("admin", "a:b")).username, "admin");
  assert.equal(await identity.adminAuth.authenticate("admin", "wrong"), null);
  assert.equal(await identity.adminAuth.users("biber"), null);
});

test("without the platform sign-in the start page opens with every file it loads, and none of them shows a run", () => {
  const page = readFileSync(require.resolve("../../../../files/javascript/page/index.html"), "utf8");
  const loaded = [...page.matchAll(/(?:src|href)="(\/[^"]*)"/g)].map(([, path]) => path);
  assert.ok(loaded.length > 1);
  const passed = (identity) => loaded.filter((path) => visit(identity, { path }).passed);
  assert.deepEqual(passed(alone(true)), loaded);
  assert.deepEqual(passed(behindProxy(true)), []);
  assert.equal(visit(alone(true), { path: "/runs.json" }).status, 401);
});

test("without the platform sign-in a header names nobody", () => {
  assert.equal(alone(true).fromHeader(`${SECRET}|/roles/x/administrator|biber`), null);
});

test("an empty secret starts nothing", () => {
  assert.throws(() => createIdentity({ secret: "", groups, open: false, local: null }), /secret/);
});
