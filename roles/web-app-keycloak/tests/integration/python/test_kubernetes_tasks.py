# covers: roles/web-app-keycloak/tasks/04_realm_import.yml roles/web-app-keycloak/tasks/04_realm_import/kubernetes.yml roles/web-app-keycloak/tasks/utils/rest_script.yml roles/web-app-keycloak/files/python/pod_rest.py roles/sys-svc-compose/tasks/utils/netns.yml roles/sys-svc-container/files/python/container_kubernetes_port.py roles/sys-svc-container/files/shell/container_kubernetes_port.sh roles/web-app-keycloak/tests/integration/python/fixtures/pod_container.sh roles/web-app-keycloak/tests/integration/python/fixtures/kubernetes_tasks.yml

from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

_caller = importlib.import_module(
    "roles.web-app-keycloak.tests.integration.python.test_directory_users_reaches_keycloak"
)
FIXTURES = Path(__file__).parent / "fixtures"
REALM = {"realm": "probe", "displayName": "Prüfung", "users": [{"username": "alice"}]}
ADMIN = {"STUB_ADMIN": "administrator", "STUB_PASSWORD": "pass word=1&2"}
TOKEN = uuid.uuid4().hex


class AdminApi(BaseHTTPRequestHandler):
    """Answer for one user, and give a token to the administrator only.

    Attributes:
        user: the user of the realm.
    """

    user: ClassVar[dict[str, Any]] = {}

    def _body(self) -> str:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()

    def _answer(self, status: int, content: Any) -> None:
        body = json.dumps(content).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        form = dict(urllib.parse.parse_qsl(self._body()))
        known = [form.get("username"), form.get("password")] == list(ADMIN.values())
        self._answer(200 if known else 401, {"access_token": TOKEN, "expires_in": 300})

    def do_GET(self) -> None:
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._answer(401, {})
        elif self.path == "/admin/realms/probe/users/sub-1":
            self._answer(200, self.user)
        else:
            self._answer(200, [])

    def do_PUT(self) -> None:
        self.user.update(json.loads(self._body()))
        self._answer(204, None)

    def log_message(self, *_args: object) -> None:
        pass


class TestKubernetesTasks(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name)
        AdminApi.user = {"id": "sub-1", "username": "alice", "firstName": "Älis"}
        server = ThreadingHTTPServer(("127.0.0.1", 0), AdminApi)
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = _caller._build(cls.root, "compose")
        services = _caller._service(_caller.KEYCLOAK, "keycloak", "name", "ports")
        services["ports"]["internal"]["http"] = server.server_port
        applications = {_caller.KEYCLOAK: {"services": {"keycloak": services}}}
        (cls.root / "lookup_plugins/config.py").write_text(
            _caller.CONFIG_LOOKUP.format(applications=repr(applications))
        )
        (cls.root / "realm.json").write_text(json.dumps(REALM))
        for name, fixture in (
            ("bin/container", "pod_container.sh"),
            ("play.yml", "kubernetes_tasks.yml"),
        ):
            (cls.root / name).unlink()
            (cls.root / name).symlink_to(FIXTURES / fixture)
        wrapper = _caller.PROJECT_ROOT / "roles" / "sys-svc-container"
        (cls.root / "roles" / "sys-svc-container").symlink_to(wrapper)
        relay = cls.root / "bin" / "container-kubernetes-port"
        shutil.copy(wrapper / "files/python/container_kubernetes_port.py", relay)
        relay.chmod(0o755)
        cls.done = subprocess.run(
            ["ansible-playbook", "-i", "localhost,", str(cls.root / "play.yml")],
            cwd=str(cls.root),
            env={**env, **ADMIN, "STUB_STATE": str(cls.root)},
            capture_output=True,
            text=True,
            check=False,
            timeout=_caller.PLAYBOOK_TIMEOUT,
        )

    def _made(self, name: str) -> str:
        path = self.root / name
        self.assertTrue(path.exists(), self.done.stdout + self.done.stderr)
        return path.read_text()  # nocheck: cache-read  the play just wrote it

    def test_a_missing_realm_is_created_in_the_running_pod_once(self) -> None:
        self.assertEqual(json.loads(self._made("realm")), REALM)
        calls = self._made("argv").splitlines()
        self.assertEqual(sum("create realms" in call for call in calls), 1, calls)

    def test_a_script_reaches_the_admin_port_of_the_pod(self) -> None:
        (result,) = json.loads(self._made("results.json"))
        self.assertEqual(result["outcome"], "updated")
        self.assertEqual(
            AdminApi.user,
            {
                "id": "sub-1",
                "username": "alice",
                "firstName": "Älis",
                "attributes": {"nextcloud_uid": ["alice"]},
            },
        )

    def test_no_argument_carries_the_password_or_the_token(self) -> None:
        calls = self._made("argv")
        self.assertIn("printenv", calls)
        self.assertNotIn(ADMIN["STUB_PASSWORD"], calls)
        self.assertNotIn(TOKEN, calls)


if __name__ == "__main__":
    unittest.main()
