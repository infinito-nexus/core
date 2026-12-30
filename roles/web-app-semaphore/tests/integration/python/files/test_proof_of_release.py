from __future__ import annotations

import importlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.test_proof_of_release"
)
PROOF = _unit.PROOF
load = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.test_release_host"
).load

INVENTORY_SSH = {
    "ansible_ssh_args": "-o ControlMaster=auto -o ControlPath=/tmp/cp",
    "ansible_ssh_private_key_file": "/nonexistent/inventory_key",
    "ansible_ssh_common_args": "-i /nonexistent/common_key",
    "ansible_ssh_extra_args": "-i /nonexistent/extra_key",
    "ansible_password": "inventory-password",
    "ansible_connection": "local",
}
SEEN = [*sorted(INVENTORY_SSH), "ansible_user"]


class ProofVarsTests(unittest.TestCase):
    def setUp(self):
        self.mod = load(PROOF, "proof_of_release")
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        host_vars = " ".join(f"{k}='{v}'" for k, v in INVENTORY_SSH.items())
        (self.root / "inventory").write_text(
            f"[all]\n203.0.113.10 ansible_user=admin {host_vars}\n", encoding="utf-8"
        )

    def resolved(self, user, extra):
        """Args:
        user: the ``--user`` of ``proof-vars``.
        extra: whether the proof vars go in as extra vars.

        Returns:
            The value of every name of ``SEEN`` as ansible resolves it for the host.
        """
        vars_file = self.root / f"proof-{user}.json"
        stdout = io.StringIO()
        argv = ["proof-vars", str(self.root)] + (
            [] if user is None else ["--user", user]
        )
        self.assertEqual(self.mod.main(argv, stdout), 0)
        vars_file.write_text(stdout.getvalue(), encoding="utf-8")
        tree = self.root / f"tree-{user}-{extra}"
        command = [
            str(Path(sys.executable).with_name("ansible")),
            "203.0.113.10",
            "-i",
            str(self.root / "inventory"),
            "-t",
            str(tree),
            "-m",
            "ansible.builtin.debug",
            "-a",
            "msg={{ [" + ", ".join(SEEN) + "] }}",
        ] + (["-e", f"@{vars_file}"] if extra else [])
        subprocess.run(command, check=True, capture_output=True, cwd=self.root)
        result = tree / "203.0.113.10"
        shown = json.loads(
            result.read_text(  # nocheck: cache-read tempdir
                encoding="utf-8"
            )
        )["msg"]
        return dict(zip(SEEN, shown, strict=True))

    def test_the_proof_vars_outrank_every_inventory_ssh_setting(self):
        for user, login in ((None, "admin"), ("root", "root")):
            with self.subTest(user=user):
                seen = self.resolved(user, extra=True)
                self.assertEqual(seen["ansible_user"], login)
                self.assertEqual(seen["ansible_connection"], "ssh")
                self.assertEqual(
                    seen["ansible_ssh_private_key_file"], str(self.root / "agent.pub")
                )
                for name in (
                    "ansible_ssh_common_args",
                    "ansible_ssh_extra_args",
                    "ansible_password",
                ):
                    self.assertEqual(seen[name], "", name)
                args = seen["ansible_ssh_args"]
                for option in (
                    "ControlPath=none",
                    "IdentitiesOnly=yes",
                    "BatchMode=yes",
                    "PasswordAuthentication=no",
                    f"UserKnownHostsFile={self.root / 'known_hosts'}",
                ):
                    self.assertIn(option, args)
                self.assertNotIn("ControlMaster=auto", args)

    def test_negative_control_without_the_extra_vars_the_inventory_wins(self):
        seen = self.resolved(None, extra=False)
        self.assertEqual({k: seen[k] for k in INVENTORY_SSH}, INVENTORY_SSH)


if __name__ == "__main__":
    unittest.main()
