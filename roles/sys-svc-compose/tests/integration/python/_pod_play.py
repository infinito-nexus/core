from __future__ import annotations

import importlib
import json
import os
import select
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from utils.cache.yaml import dump_yaml
from utils.modes import KUBERNETES

from . import PROJECT_ROOT

if TYPE_CHECKING:
    import unittest
    from collections.abc import Mapping, Sequence

_wrapper = "roles.sys-svc-container.tests.integration.python.files"
_pods = importlib.import_module(f"{_wrapper}._pods")
_installed = importlib.import_module(f"{_wrapper}._installed")

FIXTURES = Path(__file__).parent / "fixtures"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
MOMENT = 0.2


class Application(BaseHTTPRequestHandler):
    """Answer JSON after a moment, but no caller that closed its sending side by then.

    Attributes:
        calls: path, body and status of each answered request.
    """

    calls: ClassVar[list[tuple[str, Any, int]]] = []

    def answer(self, path: str, body: Any) -> tuple[int, Any]:
        """
        Args:
            path: the path of the request.
            body: its JSON body.

        Returns:
            The status and the content of the answer.
        """
        raise NotImplementedError

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if select.select([self.connection], [], [], MOMENT)[0]:
            self.close_connection = True
            return
        status, content = self.answer(self.path, body)
        self.calls.append((self.path, body, status))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(content).encode())

    def log_message(self, *_args: object) -> None:
        pass


def serve(case: unittest.TestCase, application: type[Application]) -> int:
    """
    Args:
        case: the running test, which stops the server.
        application: what answers.

    Returns:
        The port it listens on.
    """
    application.calls = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), application)
    server.daemon_threads = True
    case.addCleanup(server.server_close)
    case.addCleanup(server.shutdown)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_port


def run(
    case: unittest.TestCase,
    role: str,
    service: str,
    steps: Sequence[str],
    given: Mapping[str, Any],
    programs: Mapping[str, Path],
) -> subprocess.CompletedProcess[str]:
    """
    Args:
        case: the running test, which cleans up.
        role: the role whose tasks run.
        service: the service whose pod they enter.
        steps: the task files, in their order.
        given: the variables of the play beside the mode.
        programs: stand-ins for programs of the image, by their name.

    Returns:
        The finished play.
    """
    scratch = tempfile.TemporaryDirectory()
    case.addCleanup(scratch.cleanup)
    root = Path(scratch.name)
    tools, answers = root / "bin", root / "answers"
    tools.mkdir()
    (answers / "deployment").mkdir(parents=True)
    (answers / "deployment" / f"{service}.json").write_text(
        json.dumps(_pods.deployment())
    )
    (answers / "pods.json").write_text(
        json.dumps({"items": [_pods.pod(f"{service}-a")]})
    )
    _installed.install(tools)
    for name, path in {"kubectl": FIXTURES / "pod_kubectl.sh", **programs}.items():
        (tools / name).symlink_to(path)
    for name in ("roles", "tasks", "templates", "utils"):
        (root / name).symlink_to(PROJECT_ROOT / name)
    tasks = [
        {"ansible.builtin.include_role": {"name": role, "tasks_from": step}}
        for step in steps
    ]
    play = root / "play.yml"
    dump_yaml(play, [{"hosts": "localhost", "gather_facts": False, "tasks": tasks}])
    variables = {
        "DEPLOYMENT_MODE": KUBERNETES,
        "IS_COMPOSE_MODE": False,
        "IS_SWARM_MODE": False,
        "IS_KUBERNETES_MODE": True,
        "IS_CLUSTER_MODE": True,
        "STACK_HOST": "localhost",
        "MASK_CREDENTIALS_IN_LOGS": False,
        "ansible_become": False,
        "ansible_connection": "local",
        "ansible_python_interpreter": sys.executable,
        **given,
    }
    return subprocess.run(
        [str(PLAYBOOK), "-i", "localhost,", str(play), "-e", json.dumps(variables)],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "KUBECTL_ANSWERS": str(answers),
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
