# covers: roles/web-app-xwiki/tasks/** roles/web-app-xwiki/vars/main.yml roles/web-app-xwiki/meta/services.yml roles/web-app-xwiki/files/** roles/sys-svc-compose/tasks/utils/** roles/sys-svc-container/files/** plugins/lookup/container_address.py tests/integration/infrastructure/kubernetes/_tasks.py

from __future__ import annotations

import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._tasks import (
    PLAYBOOK,
    STARTING,
    Outcome,
    outcome,
)
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.modes import COMPOSE, KUBERNETES

ROLE = "web-app-xwiki"
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks"
VERSION = "1.2.3"
REFUSED = {
    "status": 401,
    "redirected": False,
    "url": "http://127.0.0.1/rest",
    "headers": {},
    "content": "",
}


class _Wiki(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("xwiki-user", "xwiki:XWiki.superadmin")
        self.end_headers()
        self.wfile.write(f"<xwiki><version>{VERSION}</version></xwiki>".encode())

    def log_message(self, *_args) -> None:
        pass


def _debug_task() -> dict:
    blocks = load_yaml_any(str(TASKS / "02_manager_ops.yml"))
    steps = next(item["block"] for item in blocks if "block" in item)
    return next(step for step in steps if step.get("register") == "_dbg_superadmin")


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestPodRequests(unittest.TestCase):
    ready: ClassVar[Outcome]
    starting: ClassVar[Outcome]
    debugged: ClassVar[dict[str, Outcome]]

    @classmethod
    def setUpClass(cls) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Wiki)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        probe = [
            {
                "ansible.builtin.include_tasks": str(
                    TASKS / "utils" / "extensions_ready.yml"
                )
            },
            {"ansible.builtin.debug": {"msg": "ready={{ xwiki_extensions_ready }}"}},
        ]
        wiki = {
            "XWIKI_INTERNAL_URL": f"http://127.0.0.1:{server.server_address[1]}",
            "XWIKI_CORE_VERSION": VERSION,
            "XWIKI_PLUGINS": [],
            "XWIKI_OBJSTORE_ENABLED": False,
            "XWIKI_POD_PYTHON": sys.executable,
            "XWIKI_SSO_ENABLED": True,
            "XWIKI_SUPERADMIN_PASSWORD": "a-password",
        }
        refused = {
            "XWIKI_HOST_NODE": "localhost",
            "XWIKI_SUPERADMIN_PASSWORD": "a-password",
            "_super_check_ext": REFUSED,
        }
        names = {COMPOSE: "xwiki", KUBERNETES: f"{ROLE}/xwiki"}
        try:
            with ThreadPoolExecutor(4) as pool:
                ready = pool.submit(
                    outcome, ROLE, "xwiki", probe, KUBERNETES, wiki, runs=True
                )
                starting = pool.submit(
                    outcome, ROLE, "xwiki", probe, KUBERNETES, wiki, state=STARTING
                )
                debugged = {
                    mode: pool.submit(
                        outcome,
                        ROLE,
                        "xwiki",
                        [_debug_task()],
                        mode,
                        refused | {"XWIKI_LOCAL_CID": name},
                    )
                    for mode, name in names.items()
                }
                cls.ready, cls.starting = ready.result(), starting.result()
                cls.debugged = {mode: run.result() for mode, run in debugged.items()}
        finally:
            server.shutdown()
            server.server_close()

    def test_the_wiki_of_a_ready_pod_is_asked_from_inside_the_pod(self) -> None:
        self.assertEqual(0, self.ready.code, self.ready.log)
        self.assertIn("ready=True", self.ready.log)
        self.assertEqual(
            ["exec", "exec"], [call.split(maxsplit=1)[0] for call in self.ready.calls]
        )

    def test_a_pod_that_is_not_ready_gets_no_request(self) -> None:
        self.assertEqual(0, self.starting.code, self.starting.log)
        self.assertIn("ready=False", self.starting.log)
        self.assertEqual([], self.starting.calls)

    def test_a_refused_superadmin_is_looked_up_in_the_running_container(self) -> None:
        starts = {
            COMPOSE: "container exec xwiki ",
            KUBERNETES: f"exec --namespace {ROLE} ",
        }
        for mode, start in starts.items():
            with self.subTest(mode):
                run = self.debugged[mode]
                self.assertEqual(0, run.code, run.log)
                self.assertTrue(run.calls[0].startswith(start), run.calls)


if __name__ == "__main__":
    unittest.main()
