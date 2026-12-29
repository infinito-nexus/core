# covers: roles/web-app-wazuh/tasks/** roles/web-app-wazuh/vars/main.yml plugins/filter/curl.py plugins/lookup/timeout.py ansible.cfg
from __future__ import annotations

import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from tests.utils.openbao_stub import make_ca, make_leaf
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-wazuh"
TASK_FILES = ("tasks/00_core.yml", "tasks/02_security_api.yml")
INDEXER_CALL = re.compile(r"WAZUH_INDEXER_\w*URL")
WAITS = ("until", "retries", "delay", "when")
INDEXER = "wazuh.indexer"
CREDENTIALS = {"username": "erika", "password": "indexer-1"}


def _once(text: str) -> str:
    """
    Args:
        text: YAML of the role.

    Returns:
        The same YAML with calls that curl does not try again.
    """
    return text.replace("| curl }}", "| curl(retries=0) }}")


def _indexer_tasks() -> list[dict]:
    """
    Returns:
        Every task of the role that calls the indexer, tried once each.
    """
    tasks = [
        task
        for name in TASK_FILES
        for task in load_yaml_str(_once(read_text(str(ROLE / name))))
        if INDEXER_CALL.search(
            str((task.get("ansible.builtin.shell") or {}).get("cmd"))
        )
    ]
    return [
        {
            **{key: value for key, value in task.items() if key not in WAITS},
            "loop": [{"key": "demo", "value": {}, **CREDENTIALS}],
            "ignore_errors": True,
        }
        for task in tasks
    ]


class _Indexer(BaseHTTPRequestHandler):
    def _answer(self) -> None:
        self.server.asked.append(f"{self.command} {self.path}")
        body = b'{"status": "green"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._answer()

    def do_PUT(self) -> None:
        self._answer()

    def do_DELETE(self) -> None:
        self._answer()

    def log_message(self, *_args) -> None:
        pass


def _store(path: Path, key, cert) -> None:
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        + cert.public_bytes(serialization.Encoding.PEM)
    )


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
@unittest.skipUnless(shutil.which("curl"), "curl not found")
class TestIndexerCertificate(unittest.TestCase):
    def _calls(self, *, host: str, foreign: bool) -> tuple[list[str], str]:
        """
        Args:
            host: the name the server's certificate is valid for.
            foreign: whether another authority than the deployment's signed it.

        Returns:
            The requests the server got, and the output of the play.
        """
        with tempfile.TemporaryDirectory(prefix="wazuh-indexer-") as tmp:
            work = Path(tmp)
            (work / "container").symlink_to(
                Path(__file__).parent / "fixtures" / "container.sh"
            )
            own = make_ca("deployment")
            _store(work / "ca.pem", *own)
            _store(work / "admin.pem", *make_leaf(*own, "admin"))
            signer = make_ca("somebody else") if foreign else own
            _store(work / "server.pem", *make_leaf(*signer, host))
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(work / "server.pem")
            with ThreadingHTTPServer(("127.0.0.1", 0), _Indexer) as server:
                server.asked = []
                server.socket = context.wrap_socket(server.socket, server_side=True)
                threading.Thread(target=server.serve_forever, daemon=True).start()
                output = self._play(work, server.server_port)
                server.shutdown()
                return server.asked, output

    def _play(self, work: Path, port: int) -> str:
        variables = load_yaml_str(_once(read_text(str(ROLE / ROLE_FILE_VARS_MAIN))))
        dump_yaml(
            work / "vars.yml",
            {
                **{
                    name: value
                    for name, value in variables.items()
                    if name.startswith("WAZUH_INDEXER_")
                },
                "WAZUH_INDEXER_CONTAINER": INDEXER,
                "WAZUH_INDEXER_CONTAINER_ADDRESS": "indexer-address",
                "WAZUH_INDEXER_LOCAL_CID": "indexer-cid",
                "WAZUH_INDEXER_HOST_NODE": "localhost",
                "WAZUH_INDEXER_INTERNAL_PORT": port,
                "WAZUH_INDEXER_ROOT_CA": str(work / "ca.pem"),
                "WAZUH_INDEXER_ADMIN_CERT": str(work / "admin.pem"),
                "WAZUH_INDEXER_ADMIN_KEY": str(work / "admin.pem"),
                "WAZUH_INDEXER_ADMIN_USERNAME": CREDENTIALS["username"],
                "WAZUH_INDEXER_ADMIN_PASSWORD": CREDENTIALS["password"],
                "WAZUH_PLATFORM_ADMIN_USERNAME": CREDENTIALS["username"],
                "WAZUH_PLATFORM_ADMIN_HASH": "hash",
                "MASK_CREDENTIALS_IN_LOGS": False,
                "TIMEOUT_FACTOR": 1,
            },
        )
        dump_yaml(
            work / "play.yml",
            [
                {
                    "hosts": "localhost",
                    "gather_facts": False,
                    "vars": {
                        "ansible_connection": "local",
                        "ansible_python_interpreter": sys.executable,
                    },
                    "tasks": _indexer_tasks(),
                }
            ],
        )
        done = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                "localhost,",
                "-e",
                f"@{work / 'vars.yml'}",
                str(work / "play.yml"),
            ],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "PATH": f"{work}{os.pathsep}{os.environ['PATH']}",
                "NO_PROXY": "*",
                "no_proxy": "*",
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(work / "local"),
                "ANSIBLE_REMOTE_TEMP": str(work / "remote"),
                "ANSIBLE_NOCOLOR": "1",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        output = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, output)
        return output

    def test_every_call_reaches_the_indexer_of_the_deployment(self) -> None:
        asked, output = self._calls(host=INDEXER, foreign=False)
        self.assertEqual(len(asked), len(_indexer_tasks()), output)

    def test_nothing_is_sent_to_a_server_that_is_not_the_indexer(self) -> None:
        for case, host, foreign in (
            ("another authority", INDEXER, True),
            ("another service of the deployment", "wazuh.manager", False),
        ):
            with self.subTest(case=case):
                asked, _ = self._calls(host=host, foreign=foreign)
                self.assertEqual(asked, [])


if __name__ == "__main__":
    unittest.main()
