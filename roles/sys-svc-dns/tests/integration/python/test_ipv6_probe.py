from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from utils.cache.yaml import dump_yaml, load_yaml_any

from . import PROJECT_ROOT

SILENT = "silent.example"
ANSWERING = ("answering.example", "other.example")
GATE = ("NETWORK_IPV6_PROBE_UNANSWERED", "NETWORK_AAAA_PUBLISHED")


class _Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    daemon_threads = True


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.headers["Host"] == SILENT:
            self.close_connection = True
            return
        self.send_error(404)

    def log_message(self, *args) -> None:
        return


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestIpv6Probe(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(prefix="ipv6-probe-"))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.server = _Server(("::1", 0), _Handler)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def _deploy(self, names: tuple[str, ...]) -> str:
        network_vars = load_yaml_any(
            str(PROJECT_ROOT / "group_vars" / "all" / "08_networks.yml")
        )
        playbook = self.work / "playbook.yml"
        dump_yaml(
            playbook,
            [
                {
                    "hosts": "all",
                    "gather_facts": False,
                    "vars": {
                        **{key: network_vars[key] for key in GATE},
                        "NETWORK_AAAA_ENABLED": True,
                        "NETWORK_IPV6_ACTIVE": True,
                        "networks": {"internet": {"ip6": "::1"}},
                        "PORT_BANDS": {"public": {"http": {"start": self.port}}},
                        "SYS_SVC_DNS_PROBE_DOMAINS": list(names),
                    },
                    "tasks": [
                        {
                            "ansible.builtin.include_tasks": str(
                                PROJECT_ROOT
                                / "roles"
                                / "sys-svc-dns"
                                / "tasks"
                                / "ipv6_probe.yml"
                            )
                        },
                        {
                            "ansible.builtin.debug": {
                                "msg": "published={{ NETWORK_AAAA_PUBLISHED | bool }}"
                            }
                        },
                    ],
                }
            ],
        )
        env = dict(os.environ)
        env.update(
            {
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(self.work / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(self.work / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
            }
        )
        result = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                "localhost,",
                "-c",
                "local",
                "-e",
                f"ansible_python_interpreter={sys.executable}",
                str(playbook),
            ],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return " ".join(result.stdout.split())

    def test_one_unanswered_domain_is_reported_and_withholds_every_aaaa(self):
        output = self._deploy((*ANSWERING, SILENT))

        self.assertIn(
            f"{SILENT} got no response at [::1]:{self.port} (RemoteDisconnected:",
            output,
        )
        self.assertIn(
            "so this deploy publishes no AAAA record and withdraws the ones it manages",
            output,
        )
        for name in ANSWERING:
            self.assertNotIn(f"{name} got no response", output)
        self.assertIn("published=False", output)
        self.assertNotIn("published=True", output)

    def test_every_domain_answering_publishes_and_reports_nothing(self):
        output = self._deploy(ANSWERING)

        self.assertNotIn("got no response", output)
        self.assertIn("published=True", output)
        self.assertNotIn("published=False", output)


if __name__ == "__main__":
    unittest.main()
