"""Run tasks of a role with its own variables, where containers answer from here."""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

_tests = "roles.sys-svc-container.tests.integration.python.files"
_pods = importlib.import_module(f"{_tests}._pods")
_installed = importlib.import_module(f"{_tests}._installed")

FIXTURES = Path(__file__).parent / "fixtures"
KUBECTL = (
    PROJECT_ROOT
    / "roles/sys-svc-compose/tests/integration/python/fixtures/pod_kubectl.sh"
)
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")


@contextmanager
def app(status: Callable[[str], int]) -> Iterator[tuple[int, list[str]]]:
    """
    Args:
        status: the answer to a request, given its method and path as one text.

    Yields:
        The port of a server on this machine, and the list of its requests.
    """
    asked: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            request = f"{self.command} {self.path}"
            asked.append(request)
            self.send_response(status(request))
            self.end_headers()

        def do_GET(self) -> None:
            self._answer()

        def do_HEAD(self) -> None:
            self._answer()

        def log_message(self, *_args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1], asked
    finally:
        server.shutdown()
        server.server_close()


def _programs(mode: str, folder: Path, service: str) -> dict[str, str]:
    """
    Args:
        mode: the deployment mode.
        folder: takes the programs of the host.
        service: the service that runs.

    Returns:
        The variables these programs read.
    """
    folder.mkdir()
    (folder / "python").symlink_to(sys.executable)
    if mode != KUBERNETES:
        for name in ("container", "nsenter"):
            (folder / name).symlink_to(FIXTURES / f"{name}.sh")
        return {}
    _installed.install(folder)
    (folder / "kubectl").symlink_to(KUBECTL)
    answers = folder / "answers"
    (answers / "deployment").mkdir(parents=True)
    (answers / "deployment" / f"{service}.json").write_text(
        json.dumps(_pods.deployment())
    )
    (answers / "pods.json").write_text(json.dumps({"items": [_pods.pod("app-a")]}))
    return {"KUBECTL_ANSWERS": str(answers)}


def outcome(
    role: str,
    tasks: list[dict],
    mode: str,
    service: str,
    variables: Mapping[str, Any],
    result: str,
) -> Any:
    """
    Args:
        role: the role whose variables and filters the tasks use.
        tasks: what to run.
        mode: the deployment mode.
        service: the service that runs.
        variables: what a deploy would have set before.
        result: the expression to return when nothing failed.

    Returns:
        The value of *result*, or the message of the task that failed.
    """
    home = PROJECT_ROOT / "roles" / role
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / "roles").symlink_to(PROJECT_ROOT / "roles")
        out, playbook = root / "outcome.json", root / "play.yml"
        kept = {"ansible.builtin.set_fact": {"outcome": f"{{{{ {result} }}}}"}}
        failed = {
            "ansible.builtin.set_fact": {"outcome": "{{ ansible_failed_result.msg }}"}
        }
        written = {
            "dest": str(out),
            "mode": "0644",
            "content": "{{ outcome | to_json }}",
        }
        dump_yaml(
            playbook,
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "vars_files": [str(home / ROLE_FILE_VARS_MAIN)],
                    "tasks": [
                        {"block": [*tasks, kept], "rescue": [failed]},
                        {"ansible.builtin.copy": written},
                    ],
                }
            ],
        )
        given = {
            **variables,
            "DEPLOYMENT_MODE": mode,
            "IS_COMPOSE_MODE": mode == COMPOSE,
            "IS_KUBERNETES_MODE": mode == KUBERNETES,
            "IS_SWARM_MODE": mode == SWARM,
            "STACK_HOST": "localhost",
            "ansible_become": False,
            "ansible_python_interpreter": sys.executable,
        }
        programs = root / "bin"
        filters = f"{PROJECT_ROOT / 'plugins/filter'}:{home / 'filter_plugins'}"
        done = subprocess.run(
            [str(PLAYBOOK), "-i", "localhost,", str(playbook), "-e", json.dumps(given)],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                **_programs(mode, programs, service),
                "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_FILTER_PLUGINS": filters,
                "ANSIBLE_HOME": str(root / "ansible"),
                "ANSIBLE_NOCOLOR": "1",
                "ANSIBLE_REMOTE_TEMP": str(root / "ansible-remote"),
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=900,
        )
        if not out.is_file():
            raise AssertionError(done.stdout + done.stderr)
        return json.loads(read_text(str(out)))
