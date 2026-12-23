const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const { safeLines } = require(path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/e2e/playwright/lib/task-lines.js"));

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

test("a third-party error inside a yaml result body stays out", () => {
  const report = picked(
    "TASK [web-app-gitea : 📥 Clone the inventory] ***",
    "fatal: [main]: FAILED! => changed=true",
    "  cmd: git clone https://user:s3cr3t@git.example/repo.git",
    "  stderr: |-",
    "    fatal: unable to access 'https://user:s3cr3t@git.example/repo.git/': 403",
    "    ERROR! s3cr3t",
    "    [ERROR]: s3cr3t",
    "    failed s3cr3t",
    "  stderr_lines:",
    "  - 'fatal: unable to access ''https://user:s3cr3t@git.example/repo.git/'': 403'",
    "  - failed s3cr3t",
  );
  assert.equal(report, "TASK [web-app-gitea : 📥 Clone the inventory] *** fatal: [main]: FAILED!");
  assert.doesNotMatch(report, /s3cr3t/);
});

test("a script's own failed line reaches the report, at top level and inside a body", () => {
  const own = "members.py: failed the workspace ws-1 has no organization";
  const body = "organization.py: failed 2 organizations carry the marker of ws-1";
  const report = picked(
    own,
    "TASK [web-app-keycloak : ⚠️ Workspace | Fail on a refused or failed organization step] ***",
    "fatal: [main]: FAILED! => changed=false",
    "  msg:",
    `  - '${body}'`,
  );
  assert.equal(
    report,
    `${own}\nTASK [web-app-keycloak : ⚠️ Workspace | Fail on a refused or failed organization step] *** fatal: [main]: FAILED!\n${body}`,
  );
});

test("negative control: an unnamed failed line stays out, also at top level", () => {
  assert.equal(picked("failed token=s3cr3t", "  - failed token=s3cr3t"), "(none)");
});

test("negative control: ordinary output and result bodies stay out", () => {
  assert.equal(picked('ok: [main] => {"password": "hunter2"}', "changed: [main]", "PLAY RECAP ***"), "(none)");
});
