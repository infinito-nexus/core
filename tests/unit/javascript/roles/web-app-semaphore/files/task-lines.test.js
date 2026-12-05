const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const { safeLines } = require(path.join(PROJECT_ROOT, "roles/web-app-semaphore/files/playwright/task-lines.js"));

function picked(...lines) {
  return safeLines({ lines });
}

test("a bash error of an app-control script reaches the report", () => {
  const line = "/opt/app-control/workspace.sh: line 61: python3: command not found";
  assert.equal(picked("workspace.sh: apply ws-1", line), `workspace.sh: apply ws-1\n${line}`);
});

test("the refusal of the OpenBao pre-flight reaches the report", () => {
  const line = "bao/preflight.py: login to https://openbao.example refused";
  assert.equal(picked(line), line);
});

test("ansible start-up errors reach the report in both formats", () => {
  assert.equal(picked("ERROR! the playbook: playbook-workspace.yml could not be found"), "ERROR! the playbook: playbook-workspace.yml could not be found");
  assert.equal(picked("[ERROR]: Unable to parse inventory"), "[ERROR]: Unable to parse inventory");
});

test("a failed ansible step reports its banner and host, never its result body", () => {
  const report = picked(
    "TASK [web-app-keycloak : 🔑 Read the admin token] ***",
    'fatal: [main]: FAILED! => {"msg": "token=s3cr3t"}',
    "[ERROR]: Task failed: Action failed: token=s3cr3t",
  );
  assert.equal(report, "TASK [web-app-keycloak : 🔑 Read the admin token] *** fatal: [main]: FAILED!");
  assert.doesNotMatch(report, /s3cr3t/);
});

test("a failed loop item reports its banner, host and item, never its result body", () => {
  const report = picked(
    "TASK [web-app-semaphore : 🔑 Store the runner token] ***",
    'failed: [main] (item=runner-1) => {"ansible_loop_var": "item", "msg": "token=s3cr3t"}',
  );
  assert.equal(report, "TASK [web-app-semaphore : 🔑 Store the runner token] *** failed: [main] (item=runner-1)");
  assert.doesNotMatch(report, /s3cr3t/);
});

test("a script's own failed line still reaches the report", () => {
  const line = "failed 2 organizations carry the marker of ws-1";
  assert.equal(picked(line), line);
});

test("negative control: ordinary output and result bodies stay out", () => {
  assert.equal(picked('ok: [main] => {"password": "hunter2"}', "changed: [main]", "PLAY RECAP ***"), "(none)");
});
