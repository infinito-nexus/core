from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from . import PROJECT_ROOT
from ._script_shims import (
    COMMIT,
    HOST,
    HOST_KEY,
    ScriptRunner,
    deploy_env,
    openbao_login,
)
from ._semaphore_fake import WORKSPACE_ID
from .provision._fake_sandbox import OUTPUTS, Sandbox

DRIVER = (
    PROJECT_ROOT
    / "roles/web-app-semaphore/tests/integration/python/fixtures/provision_test_body.js"
)
SPECS = PROJECT_ROOT / "roles/web-app-semaphore/tests/e2e/playwright"
PERSONA_UTILS = PROJECT_ROOT / "roles/test-e2e-playwright/files/personas/utils"
INTERNALS = PROJECT_ROOT / "tests/unit/javascript/utils/internals.js"
BIN = Path(sys.executable).parent
ROLE = "web-svc-api"
DEPLOY_DOMAIN = "provision: the deploy domain equals the provision fqdn"
STATE_KEY = "provision: the state is encrypted with the workspace key"
UNREADABLE_STATE = """
Error: Error refreshing state

decryption failed for all provided methods
attempted decryption failed for state: decryption failed: cipher: message
authentication failed
"""
REFUSED_STORAGE = """
Error: Error refreshing state

operation error S3: HeadObject, https response error StatusCode: 403,
RequestID: , HostID: , api error Forbidden: Forbidden
"""


def run_body(title, lines=(), survey=None, fqdn=""):
    """Args:
    title: the title of a test of ``test-provision.js``.
    lines: the output lines of the provision or deploy task the body reads.
    survey: the answers of the deploy task an earlier run of the body started;
        this run then serves the same order line and reads on, without them it
        ends at the start of that task.
    fqdn: the name the provision of the body returns.

    Returns:
        ``files``, the workspace files the body committed, ``secrets``, the
        OpenBao secrets it wrote, ``survey``, the answers of the deploy task it
        started, and ``outcome``: ``started`` once it started that task,
        ``passed`` at its end, else the message of its failed assertion.
    """
    run = subprocess.run(
        ["node", str(DRIVER)],
        capture_output=True,
        check=True,
        env={
            **os.environ,
            "COMMIT": COMMIT,
            "FQDN": fqdn,
            "HOST": HOST,
            "HOST_KEY": HOST_KEY,
            "INTERNALS": str(INTERNALS),
            "PERSONA_UTILS": str(PERSONA_UTILS),
            "RUN_LINES": json.dumps(list(lines)),
            "SEMAPHORE_WORKSPACE_PROBE_ROLE": ROLE,
            "SPECS": str(SPECS),
            "SURVEY": json.dumps(survey),
            "TITLE": title,
            "WORKSPACE_ID": WORKSPACE_ID,
        },
        text=True,
        timeout=60,
    )
    return json.loads(run.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestDeployDomain(unittest.TestCase):
    def test_the_test_reads_the_domain_deploy_sh_builds_for_its_inventory(self):
        body = run_body(DEPLOY_DOMAIN)
        self.assertEqual(body["outcome"], "started")
        runner = ScriptRunner()
        self.addCleanup(runner.cleanup)
        (runner.bin / "ansible-inventory").unlink()
        for name, text in body["files"].items():
            path = runner.checkout / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
        env = {
            **openbao_login(self, body["secrets"]),
            **deploy_env(**body["survey"]),
            "PATH": os.pathsep.join(map(str, (runner.bin, BIN, os.environ["PATH"]))),
            "INFINITO_SRC_DIR": str(PROJECT_ROOT),
        }
        run = runner.run("deploy.sh", env, ("devices.yml",))
        domain = f"{env['DNS_LABEL']}.ws-{WORKSPACE_ID}.{env['WORKSPACE_DNS_ZONE']}"
        lines = (run.stdout + run.stderr).splitlines()
        for printed, fqdn, outcome in (
            (lines, domain, "passed"),
            (lines, f"other-{domain}", "must be the fqdn its provision returned"),
            ((), domain, "must print a line matching"),
        ):
            with self.subTest(printed=len(printed), fqdn=fqdn):
                self.assertIn(
                    outcome,
                    run_body(DEPLOY_DOMAIN, printed, body["survey"], fqdn)["outcome"],
                    run.stderr,
                )


@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestForeignState(unittest.TestCase):
    def refused(self, command, error):
        """Args:
        command: the ``tofu`` command that fails over a state the bucket holds.
        error: what ``tofu`` prints then.

        Returns:
            The outcome of the test body over the output of that task.
        """
        sandbox = Sandbox()
        self.addCleanup(sandbox.close)
        sandbox.tfvars()
        sandbox.platform.objects[f"ws-{WORKSPACE_ID}-state/SO-2026/1.tfstate"] = b"x"
        sandbox.set_plan({"outputs": OUTPUTS, "fail": command, "error": error})
        run = sandbox.run("provision-incus")
        self.assertEqual(run.returncode, 1, run.stderr)
        return run_body(STATE_KEY, (run.stdout + run.stderr).splitlines())["outcome"]

    def test_the_test_expects_the_refusal_of_a_state_init_cannot_decrypt(self):
        self.assertEqual(self.refused("init", UNREADABLE_STATE), "passed")

    def test_another_failure_of_init_fails_the_test(self):
        for error in (REFUSED_STORAGE, "Error: Failed to install provider"):
            with self.subTest(error=error):
                self.assertIn(
                    'must print "decryption failed for all provided methods"',
                    self.refused("init", error),
                )

    def test_a_failure_after_init_fails_the_test(self):
        self.assertIn(
            'must print "tofu init exited with"',
            self.refused("apply", UNREADABLE_STATE),
        )


if __name__ == "__main__":
    unittest.main()
