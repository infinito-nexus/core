from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import run_plays, write_inventory
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.domains.default_primary import default_domain_primary
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

ROLE = PROJECT_ROOT / "roles/sys-ca-selfsigned"
STORING = ROLE / "tests/integration/python/files/fixtures/storing_trust_tool_stub.sh"
PROGRAMS = ("ansible.builtin.script", "ansible.builtin.command")
TRUST = ("_ca_public_bundle", "BIN_CA_TRUST")


def _trust_steps() -> list[dict]:
    """
    Returns:
        The tasks of the role that read or fill the trust store of the host, in
        the order in which a deploy runs them.
    """
    return [
        task
        for task in load_yaml_any(str(ROLE / "tasks/00_core.yml"))
        for program in PROGRAMS
        if any(name in json.dumps(task.get(program)) for name in TRUST)
    ]


@unittest.skipUnless(shutil.which("openssl"), "openssl not found")
class TestTrustBundle(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.own, self.public = self.root / "root-ca.crt", self.root / "public.crt"
        self.bundle = self.root / "ca-bundle.crt"
        self._certificate(self.own, "Own")
        self._certificate(self.public, "Public")
        role = self.root / "roles" / ROLE.name
        (role / "tasks").mkdir(parents=True)
        (role / "files").symlink_to(ROLE / "files")
        (role / ROLE_FILE_TASKS_MAIN).write_text(json.dumps(_trust_steps()))
        write_inventory(self.root, {}, {"localhost": {}})

    def _certificate(self, path: Path, name: str) -> None:
        subprocess.run(
            [
                *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes"),
                *("-subj", f"/CN={name}", "-days", "2"),
                *("-keyout", str(self.root / f"{name}.key"), "-out", str(path)),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )

    def _deployed(self, *, first: bool) -> str:
        """
        Args:
            first: whether the helper of the role is new on this host.

        Returns:
            The bundle after a deploy.
        """
        given = {
            "ansible_become": False,
            "BIN_CA_TRUST": str(STORING),
            "CA_ROOT": {"cert_host": str(self.own)},
            "CA_TRUST": {"bundle_host": str(self.bundle)},
            "DOMAIN_PRIMARY": default_domain_primary(),
            "_ca_public_bundle": [str(self.public)],
            "_ca_trust_wrapper": {"changed": first},
        }
        green, printed = run_plays(
            self.root,
            [{"hosts": "localhost", "gather_facts": False, "roles": [ROLE.name]}],
            given,
            ANSIBLE_HOME=str(self.root / "ansible-home"),
            PUBLIC_BUNDLE=str(self.public),
        )
        self.assertTrue(green, printed)
        return self.bundle.read_text()  # nocheck: cache-read  each deploy writes it

    def test_the_second_deploy_leaves_the_bundle_alone(self) -> None:
        first = self._deployed(first=True)
        self.assertIn(
            read_text(str(self.own)),
            read_text(str(self.public)),
            "the deploy has to trust its own certificate on the host",
        )
        self.assertIn(read_text(str(self.own)), first)
        self.assertEqual(
            self._deployed(first=False),
            first,
            "a pod mounts the bundle under the hash of its content, so another "
            "content starts every pod anew although nobody changed anything",
        )


if __name__ == "__main__":
    unittest.main()
