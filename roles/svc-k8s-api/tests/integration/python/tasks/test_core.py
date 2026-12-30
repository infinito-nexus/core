# covers: ansible.cfg plugins/action/uri_retry.py roles/svc-k8s-api/tasks/00_core.yml roles/svc-k8s-api/vars/main.yml roles/svc-k8s-api/filter_plugins/kubernetes_inventory.py
"""What the administrator reads when the inventory or the token is no good.

The tasks run as they stand in the role, with a small server that answers for
the API of the cluster.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization

from tests.utils.openbao_stub import make_ca
from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, dump_yaml_str, load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-k8s-api"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
AUTHORITY = "certificate-authority-data"
INVENTORY_CHECK = (
    "✅ Refuse an inventory that lacks something, before anything asks the cluster"
)
TOKEN_CHECK = (
    "🔍 Ask the cluster for its version",
    "🛑 Say what to do when the cluster refuses the token",
)


def _access(server: str = "https://192.0.2.1", **cluster: str) -> str:
    """
    Args:
        server: the address of the API.
        cluster: further fields of the cluster in the file.

    Returns:
        The text of an access file.
    """
    return dump_yaml_str(
        {
            "clusters": [{"name": "c", "cluster": {"server": server, **cluster}}],
            "users": [{"name": "u", "user": {"token": "ended"}}],
        }
    )


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRefusals(unittest.TestCase):
    def _run(self, names: tuple[str, ...], **variables: Any) -> tuple[int, str]:
        """
        Args:
            names: the tasks of the role that run.
            variables: what the inventory sets.

        Returns:
            The exit code of the play and its output on one line.
        """
        tasks = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))
        with tempfile.TemporaryDirectory() as folder:
            play = {
                "hosts": "localhost",
                "connection": "local",
                "gather_facts": False,
                "vars_files": [str(ROLE / ROLE_FILE_VARS_MAIN)],
                "tasks": [task for task in tasks if task.get("name") in names],
            }
            given = {
                "ansible_python_interpreter": sys.executable,
                "ansible_become": False,
                "MASK_CREDENTIALS_IN_LOGS": True,
                **variables,
            }
            dump_yaml(Path(folder) / "play.yml", [play])
            dump_yaml(Path(folder) / "given.yml", given)
            command = [str(PLAYBOOK), "-i", "localhost,", f"{folder}/play.yml"]
            done = subprocess.run(
                [*command, "-e", f"@{folder}/given.yml"],
                cwd=str(PROJECT_ROOT),
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_FILTER_PLUGINS": os.pathsep.join(
                        (
                            str(PROJECT_ROOT / "plugins" / "filter"),
                            str(ROLE / "filter_plugins"),
                        )
                    ),
                    "ANSIBLE_HOME": f"{folder}/home",
                    "ANSIBLE_NOCOLOR": "1",
                },
                capture_output=True,
                text=True,
                check=False,
            )
        return done.returncode, " ".join((done.stdout + done.stderr).split())

    def _inventory(self, **variables: Any) -> tuple[int, str]:
        return self._run(
            (INVENTORY_CHECK,),
            **{
                "K8S_API_ACCESS": _access(**{AUTHORITY: "Q0E="}),
                "K8S_API_NAMESPACES": [],
                "KUBERNETES_REGISTRY": "",
                "KUBERNETES_STORAGE_CLASSES": {"replicated": ""},
                "NETWORK_KUBERNETES_POD_CIDR": "10.42.0.0/16",
                "NETWORK_KUBERNETES_SERVICE_CIDR": "10.43.0.0/16",
                "NETWORK_KUBERNETES_CLOSED_CIDRS": ["10.42.0.0/15"],
                "NETWORK_KUBERNETES_ENCRYPTED": True,
                **variables,
            },
        )

    def _asked(self, status: int) -> tuple[int, str]:
        """
        Args:
            status: what the API answers.
        """

        class Api(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(status)
                self.end_headers()

            def log_message(self, *_words: object) -> None:
                return

        server = HTTPServer(("127.0.0.1", 0), Api)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        address = f"http://127.0.0.1:{server.server_port}"
        _, authority = make_ca("the cluster")
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "ca.crt").write_bytes(
                authority.public_bytes(serialization.Encoding.PEM)
            )
            return self._run(
                TOKEN_CHECK,
                K8S_API_ACCESS=_access(address),
                KUBERNETES_ACCESS_DIR=folder,
            )

    def test_a_complete_inventory_goes_on(self) -> None:
        code, said = self._inventory()
        self.assertEqual(0, code, said)

    def test_an_access_file_without_a_certificate_authority_is_named(self) -> None:
        code, said = self._inventory(K8S_API_ACCESS=_access())
        self.assertNotEqual(0, code)
        self.assertIn(f"{AUTHORITY} in the access file is not set", said)

    def test_an_empty_access_file_is_one_line(self) -> None:
        code, said = self._inventory(K8S_API_ACCESS="")
        self.assertNotEqual(0, code)
        self.assertIn("access_file of svc-k8s-api is not set", said)
        self.assertNotIn(AUTHORITY, said)

    def test_a_kind_of_volume_nobody_knows_is_named(self) -> None:
        code, said = self._inventory(KUBERNETES_STORAGE_CLASSES={"volumes": "fast"})
        self.assertNotEqual(0, code)
        self.assertIn("replicated of KUBERNETES_STORAGE_CLASSES is not set", said)

    def test_a_network_nobody_calls_encrypted_stops_the_deploy(self) -> None:
        for stated in (False, "false", ""):
            with self.subTest(stated=stated):
                code, said = self._inventory(NETWORK_KUBERNETES_ENCRYPTED=stated)
                self.assertNotEqual(0, code)
                self.assertIn("true of NETWORK_KUBERNETES_ENCRYPTED is not set", said)

    def test_a_token_that_ended_leads_to_a_new_one(self) -> None:
        code, said = self._asked(401)
        self.assertNotEqual(0, code)
        self.assertIn("refuses the token", said)
        self.assertIn("Create a new one", said)
        self.assertIn("docs/administration/kubernetes.md", said)

    def test_a_token_the_cluster_takes_goes_on(self) -> None:
        code, said = self._asked(200)
        self.assertEqual(0, code, said)


if __name__ == "__main__":
    unittest.main()
