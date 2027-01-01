# covers: roles/web-app-jellyfin/** roles/sys-svc-compose/** roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/tests/integration/python/files/** roles/web-app-jellyfin/tests/integration/python/** tasks/utils/** plugins/** utils/** group_vars/**

from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar, NamedTuple

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml
from utils.modes import COMPOSE, KUBERNETES

_wrapper = "roles.sys-svc-container.tests.integration.python.files"
_pods = importlib.import_module(f"{_wrapper}._pods")
_installed = importlib.import_module(f"{_wrapper}._installed")

ROLE = "web-app-jellyfin"
FIXTURES = Path(__file__).parent / "fixtures"
NO_SLEEP = Path(__file__).parent / "files" / "fixtures" / "sleep.sh"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
TOKEN = "a-session-token"
PASSWORD = 'pa"ss\\w\u00f6rd'
TITLE = "M\u00e9diath\u00e8que"
CIDRS = ["10.42.0.0/16"]
OWN_CSS = 'body::before { content: "\\201C \u2713"; }'


class _Jellyfin(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Answers)
        self.wizard_completed = False
        self.accounts = {"closed": True, "open": False}
        self.kept = {
            "/System/Configuration/network": {"KnownProxies": [], "Port": 8096},
            "/System/Configuration/branding": {
                "CustomCss": f"/*infinito-design*/old/*/infinito-design*/{OWN_CSS}"
            },
            "/System/Configuration": {"ServerName": "", "UICulture": "en-US"},
        }
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _Answers(BaseHTTPRequestHandler):
    server: _Jellyfin

    def _answer(self, status: int, body: object = None) -> None:
        self.send_response(status)
        self.end_headers()
        if body is not None:
            self.wfile.write(json.dumps(body, separators=(",", ":")).encode())

    def _signed_in(self) -> bool:
        return self.headers["Authorization"] == f'MediaBrowser Token="{TOKEN}"'

    def do_GET(self) -> None:
        if self.path == "/System/Info/Public":
            done = self.server.wizard_completed
            self._answer(200, {"StartupWizardCompleted": done})
        elif self.path == "/Users":
            accounts = self.server.accounts.items()
            listed = [{"Id": name, "HasPassword": has} for name, has in accounts]
            self._answer(200 if self._signed_in() else 401, listed)
        elif self.path not in self.server.kept:
            self._answer(200, {})
        elif self._signed_in():
            self._answer(200, self.server.kept[self.path])
        else:
            self._answer(401)

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"] or 0))
        if self.path == "/Users/AuthenticateByName":
            good = json.loads(body) == {"Username": "root", "Pw": PASSWORD}
            self._answer(200 if good else 401, {"AccessToken": TOKEN} if good else None)
        elif self.path.startswith("/Startup/"):
            refused = self.server.wizard_completed
            if self.path == "/Startup/Complete":
                self.server.wizard_completed = True
            self._answer(401 if refused else 204)
        elif self.path.startswith("/Users/Password?userId="):
            if self._signed_in() and json.loads(body)["NewPw"]:
                self.server.accounts[self.path.partition("=")[2]] = True
            self._answer(204 if self._signed_in() else 401)
        elif self.path in self.server.kept:
            if self._signed_in():
                self.server.kept[self.path] = json.loads(body)
            self._answer(204 if self._signed_in() else 401)
        else:
            self._answer(204)

    def log_message(self, *_args) -> None:
        pass


class _Outcome(NamedTuple):
    """Args:
    log: what the play printed.
    code: the exit status of the play.
    calls: what the tasks asked of the container engine or the cluster.
    kept: the settings the server holds afterwards, by path.
    accounts: whether each account of the server has a password afterwards.
    """

    log: str
    code: int
    calls: list[str]
    kept: dict[str, dict]
    accounts: dict[str, bool]


def _stand_ins(root: Path, mode: str) -> Path:
    """
    Args:
        root: an empty folder for this run.
        mode: the deployment mode of the play.

    Returns:
        The folder with the commands the tasks find instead of the real ones.
    """
    tools = root / "bin"
    tools.mkdir(parents=True)
    (tools / "sleep").symlink_to(NO_SLEEP)
    if mode == KUBERNETES:
        _installed.install(tools)
        kubectl = tools / "kubectl"
        kubectl.write_text(_pods.KUBECTL)
        kubectl.chmod(0o755)
    else:
        for name in ("container", "nsenter"):
            (tools / name).symlink_to(FIXTURES / f"{name}.sh")
    return tools


def _variables(root: Path, mode: str, port: int) -> dict[str, object]:
    """
    Args:
        root: the folder of this run.
        mode: the deployment mode of the play.
        port: where the server listens on this machine.

    Returns:
        The variables of a deployment that signs in with accounts of the server.
    """
    switches = ("DESIGN_ENABLED", "LDAP_ENABLED", "LOGIN_LDAP", "LOGIN_SSO")
    return {
        "DEPLOYMENT_MODE": mode,
        "IS_COMPOSE_MODE": mode == COMPOSE,
        "IS_SWARM_MODE": False,
        "IS_KUBERNETES_MODE": mode == KUBERNETES,
        "IS_CLUSTER_MODE": mode == KUBERNETES,
        "IS_STACK_HOST": True,
        "IS_SHARED_STATE_WRITER": True,
        "STACK_HOST": "localhost",
        "MASK_CREDENTIALS_IN_LOGS": False,
        "DIR_RBAC_SYNC": str(root / "rbac"),
        "NETWORK_TRUSTED_PROXY_CIDRS": CIDRS,
        "JELLYFIN_NAME": "jellyfin",
        "JELLYFIN_API": f"http://127.0.0.1:{port}",
        "JELLYFIN_ADMIN_USERNAME": "root",
        "JELLYFIN_ADMIN_PASSWORD": PASSWORD,
        "JELLYFIN_SETTINGS": {"server_name": TITLE},
        "JELLYFIN_LOGIN_NATIVE": True,
        "JELLYFIN_MCP_ENABLED": False,
        "JELLYFIN_SSO_ENABLED": False,
        **{f"JELLYFIN_{name}": False for name in switches},
        "ansible_become": False,
        "ansible_connection": "local",
        "ansible_python_interpreter": sys.executable,
    }


def _play(
    root: Path, tools: Path, variables: dict[str, object]
) -> subprocess.CompletedProcess[str]:
    """
    Args:
        root: the folder of this run; the calls land in its file ``calls``.
        tools: the folder with the commands the tasks find first.
        variables: what the play knows about the deployment.

    Returns:
        The ended play over the main tasks of the role.
    """
    for name in ("roles", "tasks", "templates", "utils"):
        (root / name).symlink_to(PROJECT_ROOT / name)
    answers = {
        "KUBECTL_ANSWER": _pods.deployment(),
        "KUBECTL_PODS": {"items": [_pods.pod("jellyfin-a")]},
        "KUBECTL_JOBS": {"items": []},
    }
    for name, answer in answers.items():
        (root / name).write_text(json.dumps(answer))
    play = root / "play.yml"
    tasks = [{"ansible.builtin.include_role": {"name": ROLE}}]
    dump_yaml(play, [{"hosts": "localhost", "gather_facts": False, "tasks": tasks}])
    given = ["-i", "localhost,", str(play), "-e", json.dumps(variables)]
    return subprocess.run(
        [str(PLAYBOOK), *given],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            **{name: str(root / name) for name in answers},
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(root / "calls"),
            "KUBECTL_LOG": str(root / "calls"),
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_ROLES_PATH": str(PROJECT_ROOT / "roles"),
            "ANSIBLE_HOME": str(root / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(root / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(root / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )


def _run(root: Path, mode: str) -> _Outcome:
    """
    Args:
        root: an empty folder for this run.
        mode: the deployment mode of the play.

    Returns:
        What the core tasks of the role did to a server that has just started.
    """
    tools, calls, server = _stand_ins(root, mode), root / "calls", _Jellyfin()
    try:
        done = _play(root, tools, _variables(root, mode, server.server_address[1]))
    finally:
        server.shutdown()
        server.server_close()
    called = read_text(str(calls)).splitlines() if calls.is_file() else []
    log = done.stdout + done.stderr
    return _Outcome(log, done.returncode, called, server.kept, server.accounts)


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
@unittest.skipUnless(shutil.which("curl"), "curl is required")
class TestCoreModes(unittest.TestCase):
    runs: ClassVar[dict[str, _Outcome]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as scratch, ThreadPoolExecutor() as pool:
            started = {
                mode: pool.submit(_run, Path(scratch) / mode, mode)
                for mode in (COMPOSE, KUBERNETES)
            }
            cls.runs = {mode: run.result() for mode, run in started.items()}

    def test_the_tasks_end_without_a_failure(self) -> None:
        for mode, run in self.runs.items():
            with self.subTest(mode):
                self.assertEqual(0, run.code, run.log)

    def test_the_server_holds_the_settings_of_the_deployment(self) -> None:
        expected = {
            "/System/Configuration/network": {"KnownProxies": CIDRS, "Port": 8096},
            "/System/Configuration/branding": {"CustomCss": OWN_CSS},
            "/System/Configuration": {"ServerName": TITLE, "UICulture": "en-US"},
        }
        for mode, run in self.runs.items():
            with self.subTest(mode):
                self.assertEqual(expected, run.kept)

    def test_no_account_is_left_without_a_password(self) -> None:
        for mode, run in self.runs.items():
            with self.subTest(mode):
                self.assertEqual({"closed": True, "open": True}, run.accounts)

    def test_a_pod_is_restarted_and_awaited_after_each_half(self) -> None:
        rollouts = [
            call.split()[1]
            for call in self.runs[KUBERNETES].calls
            if call.startswith("rollout ")
        ]
        self.assertEqual(["restart", "status"] * 2, rollouts)

    def test_no_call_carries_the_password_or_the_token_in_its_arguments(self) -> None:
        secrets = (TOKEN, PASSWORD, json.dumps(PASSWORD)[1:-1])
        for mode, run in self.runs.items():
            with self.subTest(mode):
                self.assertTrue(run.calls)
                self.assertEqual(
                    [],
                    [c for c in run.calls if any(secret in c for secret in secrets)],
                )

    def test_compose_restarts_the_container_and_enters_its_network(self) -> None:
        calls = self.runs[COMPOSE].calls
        self.assertEqual(2, calls.count("container restart jellyfin"))
        self.assertIn("nsenter --target 4711 --net python3 -", calls)


if __name__ == "__main__":
    unittest.main()
