from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openpost"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
ACTION_PLUGINS = PROJECT_ROOT / "tests/utils/ansible/no_wait/action_plugins"


class Sibling(BaseHTTPRequestHandler):
    def log_message(self, *_arguments: object) -> None:
        return

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.startswith(self.server.down):
            self.server.refused += 1
            self.send_error(400)
            return
        if self.path.startswith(self.server.maintenance):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.server.registered += 1
        body = json.dumps(
            {
                "client_id": f"id-{self.server.registered}",
                "client_secret": f"secret-{self.server.registered}",
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class PlayFixture:
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def play(self, tasks: list, extra: dict, handlers: list) -> int:
        """Args:
            tasks: the tasks of the play.
            extra: the variables of the play.
            handlers: the handlers of the play.

        Returns:
            The exit code of ansible-playbook.
        """
        book = self.root / "play.yml"
        dump_yaml(
            book,
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "tasks": tasks,
                    "handlers": handlers,
                }
            ],
        )
        variables = {
            "ansible_python_interpreter": sys.executable,
            "STACK_HOST": "localhost",
            "MASK_CREDENTIALS_IN_LOGS": False,
            **extra,
        }
        return subprocess.run(
            [
                str(PLAYBOOK),
                "-i",
                "localhost,",
                str(book),
                "-e",
                json.dumps(variables),
            ],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_ACTION_PLUGINS": os.pathsep.join(
                    [str(ACTION_PLUGINS), str(PROJECT_ROOT / "plugins/action")]
                ),
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(self.root / "ansible-home"),
                "ANSIBLE_LOCAL_TEMP": str(self.root / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(self.root / "ansible-remote"),
            },
            capture_output=True,
            check=False,
        ).returncode


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRegisteredApps(PlayFixture, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.sibling = ThreadingHTTPServer(("127.0.0.1", 0), Sibling)
        self.sibling.registered = 0
        self.sibling.refused = 0
        self.sibling.down = "/nobody"
        self.sibling.maintenance = "/nobody"
        threading.Thread(target=self.sibling.serve_forever, daemon=True).start()
        self.addCleanup(self.sibling.server_close)
        self.addCleanup(self.sibling.shutdown)
        self.apps = self.root / "config" / "fediverse-apps.json"
        tasks = self.root / "tasks"
        (tasks / "fediverse").mkdir(parents=True)
        (tasks / "apps.yml").symlink_to(ROLE_DIR / "tasks/01_fediverse_apps.yml")
        dump_yaml(
            tasks / "fediverse/pixelfed_owner.yml",
            [
                {
                    "name": "Stand in for the owner of the Pixelfed app",
                    "ansible.builtin.assert": {"that": "pixelfed_answers"},
                }
            ],
        )

    def deploy(self, pixelfed_answers: bool) -> int:
        url = f"http://127.0.0.1:{self.sibling.server_address[1]}"
        instances = [
            {"platform": "mastodon", "url": f"{url}/mastodon"},
            {"platform": "pixelfed", "url": f"{url}/pixelfed"},
        ]
        return self.play(
            [{"ansible.builtin.include_tasks": str(self.root / "tasks/apps.yml")}],
            {
                "OPENPOST_URL": "https://publish.example.org",
                "OPENPOST_FEDIVERSE_APPS_HOST": str(self.apps),
                "OPENPOST_PINNED_INSTANCES": instances,
                "OPENPOST_PINNED_PIXELFED": instances[1:],
                "pixelfed_answers": pixelfed_answers,
            },
            [],
        )

    def test_a_deploy_that_stopped_after_the_registration_registers_no_second_app(
        self,
    ) -> None:
        self.assertNotEqual(self.deploy(pixelfed_answers=False), 0)
        self.assertEqual(self.sibling.registered, 2)
        self.assertEqual(self.deploy(pixelfed_answers=True), 0)
        self.assertEqual(self.sibling.registered, 2)
        self.assertEqual(self.stored(), {"id-1", "id-2"})

    def test_a_sibling_that_refuses_leaves_the_app_of_the_other_in_use(self) -> None:
        self.sibling.down = "/pixelfed"
        self.assertNotEqual(self.deploy(pixelfed_answers=True), 0)
        self.assertEqual(self.sibling.refused, 2)
        self.assertEqual(self.stored(), {"id-1"})
        self.sibling.down = "/nobody"
        self.assertEqual(self.deploy(pixelfed_answers=True), 0)
        self.assertEqual(self.sibling.registered, 2)
        self.assertEqual(self.stored(), {"id-1", "id-2"})

    def test_a_sibling_that_answers_without_an_app_costs_the_other_nothing(
        self,
    ) -> None:
        self.sibling.maintenance = "/pixelfed"
        self.assertNotEqual(self.deploy(pixelfed_answers=True), 0)
        self.assertEqual(self.stored(), {"id-1"})
        self.sibling.maintenance = "/nobody"
        self.assertEqual(self.deploy(pixelfed_answers=True), 0)
        self.assertEqual(self.stored(), {"id-1", "id-2"})

    def stored(self) -> set[str]:
        apps = json.loads(self.apps.read_text())  # nocheck: cache-read
        return {app["client_id"] for app in apps.values()}


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestStagedBuild(PlayFixture, unittest.TestCase):
    def test_a_failed_build_leaves_the_mark_that_repeats_it(self) -> None:
        for name, prefix in (
            ("crossposter", "OPENPOST_CROSSPOSTER"),
            ("provider", "OPENPOST_PROVIDER"),
        ):
            with self.subTest(image=name):
                context = self.root / name / "context"
                context.mkdir(parents=True)
                pending = self.root / name / "pending"
                stage = [
                    task
                    for task in load_yaml_any(
                        str(ROLE_DIR / "tasks" / name / "render.yml")
                    )
                    if "notify" in task
                ]
                failed = self.play(
                    stage,
                    {
                        "role_path": str(ROLE_DIR),
                        f"{prefix}_BUILD_CONTEXT": str(context),
                    },
                    [
                        {
                            "name": "Mark the build as pending",
                            "listen": "compose-pending",
                            "ansible.builtin.copy": {
                                "content": "",
                                "dest": str(pending),
                                "mode": "0644",
                            },
                        },
                        {
                            "name": "Stand in for a build that fails",
                            "listen": "compose-build",
                            "ansible.builtin.assert": {"that": False},
                        },
                        {
                            "name": "Stand in for the start",
                            "listen": "compose-up",
                            "ansible.builtin.assert": {"that": True},
                        },
                    ],
                )
                self.assertNotEqual(failed, 0)
                self.assertTrue((context / "Dockerfile").is_file())
                self.assertTrue(pending.is_file())
