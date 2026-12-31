# covers: roles/sys-svc-compose/tasks/utils/netns.yml roles/sys-svc-compose/tasks/utils/netns_request.yml plugins/lookup/http_request_program.py roles/sys-svc-compose/files/javascript/http_request.js roles/sys-svc-compose/files/python/http_request.py roles/sys-svc-container/files/** roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-compose/tests/integration/python/** roles/sys-svc-container/tests/integration/python/files/**

from __future__ import annotations

import importlib
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml
from utils.modes import COMPOSE, KUBERNETES

from . import PROJECT_ROOT

_wrapper = "roles.sys-svc-container.tests.integration.python.files"
_pods = importlib.import_module(f"{_wrapper}._pods")
_installed = importlib.import_module(f"{_wrapper}._installed")

UTILS = PROJECT_ROOT / "roles" / "sys-svc-compose" / "tasks" / "utils"
FIXTURES = Path(__file__).parent / "fixtures"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
NODE = shutil.which("node")
REQUEST = {
    "netns_request_argv": "{{ APP_NETNS_INTERPRETER }}",
    "netns_request_host": "{{ APP_HOST_NODE }}",
    "netns_request_method": "POST",
    "netns_request_url": "{{ url }}",
    "netns_request_headers": {"X-Given": "a header"},
    "netns_request_body": "a body",
    "netns_request_status": [201],
    "netns_request_retries": 0,
    "netns_request_delay": 0,
    "netns_request_no_log": False,
    "netns_request_result": "answer",
}


class _Echo(BaseHTTPRequestHandler):
    """Answer with a header and the body of the request after a moment.

    Attributes:
        called: the address each request was sent to.
    """

    called: ClassVar[list[str]] = []

    def do_POST(self) -> None:
        self.called.append(self.headers["Host"])
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if select.select([self.connection], [], [], 1)[0]:
            self.close_connection = True
            return
        self.send_response(201)
        self.end_headers()
        self.wfile.write(f"{self.headers['X-Given']}|".encode() + body)

    def log_message(self, *_args) -> None:
        pass


def _play(given: dict, tasks: list[dict], outcome: str) -> list[dict]:
    """
    Args:
        given: the variables ``netns.yml`` gets.
        tasks: what follows it.
        outcome: the expression to write when nothing failed.

    Returns:
        A play that writes *outcome*, or what it failed with: the error output of
        a command, the message of any other task.
    """
    resolve = {
        "ansible.builtin.include_tasks": str(UTILS / "netns.yml"),
        "vars": {"netns_output_prefix": "APP", **given},
    }
    kept = {"ansible.builtin.set_fact": {"outcome": f"{{{{ {outcome} }}}}"}}
    reason = "ansible_failed_result.stderr | default(ansible_failed_result.msg)"
    failed = {"ansible.builtin.set_fact": {"outcome": f"{{{{ {reason} }}}}"}}
    written = {
        "dest": "{{ out }}",
        "mode": "0644",
        "content": "{{ outcome | to_json }}",
    }
    return [
        {
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "tasks": [
                {"block": [resolve, *tasks, kept], "rescue": [failed]},
                {"ansible.builtin.copy": written},
            ],
        }
    ]


def _run(root: Path, name: str, mode: str, play: list[dict], url: str):
    """
    Args:
        root: the scratch folder with ``roles`` in it.
        name: the folder of this run.
        mode: the deployment mode of the play.
        play: what ``_play`` returned.
        url: where the application listens.

    Returns:
        What the play wrote.
    """
    base = root / name
    tools, answers = base / "bin", base / "answers"
    tools.mkdir(parents=True)
    (answers / "deployment").mkdir(parents=True)
    (answers / "deployment" / "app.json").write_text(json.dumps(_pods.deployment()))
    (answers / "pods.json").write_text(json.dumps({"items": [_pods.pod("app-a")]}))
    if mode == KUBERNETES:
        _installed.install(tools)
        (tools / "kubectl").symlink_to(FIXTURES / "pod_kubectl.sh")
    else:
        (tools / "container").symlink_to(FIXTURES / "pid_container.sh")
    out = base / "outcome.json"
    dump_yaml(root / f"{name}.yml", play)
    variables = {
        "url": url,
        "out": str(out),
        "APP_HOST_NODE": "localhost",
        "APP_LOCAL_CID": "web-app-x/app" if mode == KUBERNETES else "app",
        "IS_KUBERNETES_MODE": mode == KUBERNETES,
        "ansible_become": False,
        "ansible_python_interpreter": sys.executable,
    }
    done = subprocess.run(
        [
            str(PLAYBOOK),
            "-i",
            "localhost,",
            str(root / f"{name}.yml"),
            "-e",
            json.dumps(variables),
        ],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
            "KUBECTL_ANSWERS": str(answers),
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(base / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(base / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(base / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    if not out.is_file():
        raise AssertionError(done.stdout + done.stderr)
    return json.loads(read_text(str(out)))


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestNetnsModes(unittest.TestCase):
    pod: ClassVar[object] = None
    limited: ClassVar[object] = None
    unnamed: ClassVar[object] = None
    compose: ClassVar[object] = None
    node: ClassVar[object] = None
    both: ClassVar[object] = None
    connected: ClassVar[dict[str, object]] = {}
    address: ClassVar[str] = ""

    @classmethod
    def setUpClass(cls) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Echo)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.address = f"127.0.0.1:{server.server_address[1]}"
        url = f"http://{cls.address}/api"
        _Echo.called = []
        python = {"netns_pod_python": sys.executable}
        node = {"netns_pod_node": NODE}
        language = {"netns_request_language": "{{ APP_NETNS_LANGUAGE }}"}
        through = {
            program: {
                "netns_pod_connect": program,
                "netns_pod_port": server.server_address[1],
            }
            for program in ("bash", "node")
        }
        asked, hurried, scripted, by_bash, by_relay = (
            _play(
                given,
                [
                    {
                        "ansible.builtin.include_tasks": str(
                            UTILS / "netns_request.yml"
                        ),
                        "vars": {**REQUEST, **more},
                    }
                ],
                "[answer.status, answer.content, APP_NETNS_PYTHON is defined]",
            )
            for given, more in (
                (python, language),
                (python, {"netns_request_timeout": 0}),
                (node, language),
                (through["bash"], language),
                (through["node"], language),
            )
        )
        facts = (
            "[APP_NETNS_ENTER, APP_NETNS_INTERPRETER, APP_NETNS_LANGUAGE,"
            " APP_NETNS_PYTHON == APP_NETNS_INTERPRETER]"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "roles").symlink_to(PROJECT_ROOT / "roles")
            try:
                with ThreadPoolExecutor() as pool:
                    pod = pool.submit(_run, root, "pod", KUBERNETES, asked, url)
                    limited = pool.submit(
                        _run, root, "limited", KUBERNETES, hurried, url
                    )
                    unnamed = pool.submit(
                        _run, root, "unnamed", KUBERNETES, _play({}, [], facts), url
                    )
                    compose = pool.submit(
                        _run,
                        root,
                        "compose",
                        COMPOSE,
                        _play({**python, **node}, [], facts),
                        url,
                    )
                    by_node = pool.submit(_run, root, "node", KUBERNETES, scripted, url)
                    both = pool.submit(
                        _run,
                        root,
                        "both",
                        KUBERNETES,
                        _play({**python, **node}, [], facts),
                        url,
                    )
                    connected = {
                        name: pool.submit(
                            _run, root, f"by-{name}", KUBERNETES, play, url
                        )
                        for name, play in (("bash", by_bash), ("node", by_relay))
                        if shutil.which(name)
                    }
                cls.connected = {name: run.result() for name, run in connected.items()}
                cls.pod, cls.unnamed = pod.result(), unnamed.result()
                cls.compose, cls.limited = compose.result(), limited.result()
                cls.node, cls.both = by_node.result(), both.result()
            finally:
                server.shutdown()
                server.server_close()

    def test_a_call_is_sent_from_inside_the_pod(self) -> None:
        self.assertEqual([201, "a header|a body", True], self.pod)

    @unittest.skipUnless(NODE, "node is required")
    def test_a_pod_without_python_sends_the_same_call_with_node(self) -> None:
        self.assertEqual(self.pod[:2], self.node[:2])

    @unittest.skipUnless(NODE, "node is required")
    def test_what_runs_node_is_not_named_python(self) -> None:
        self.assertIs(False, self.node[2])

    def test_two_named_interpreters_stop_with_what_to_pass(self) -> None:
        self.assertIn("or netns_pod_node", self.both)

    def test_a_call_reaches_the_port_of_a_pod_without_python(self) -> None:
        for name, answer in self.connected.items():
            with self.subTest(program=name):
                self.assertEqual(self.pod, answer)
        relayed = [address for address in _Echo.called if address != self.address]
        self.assertEqual(len(self.connected), len(relayed), _Echo.called)
        if "node" not in self.connected:
            self.skipTest("node is not available in PATH")

    def test_the_time_limit_of_a_call_reaches_the_pod(self) -> None:
        self.assertIn("HTTP_TIMEOUT must be a positive integer, got '0'", self.limited)

    def test_a_pod_without_a_named_python_stops_with_what_to_pass(self) -> None:
        self.assertIn("out of reach of the host; pass netns_pod_python", self.unnamed)

    def test_compose_still_enters_the_namespace_of_the_container(self) -> None:
        enter = ["nsenter", "--target", "4711", "--net"]
        python = [*enter, "python3", "-"]
        self.assertEqual([enter, python, "python", True], self.compose)


if __name__ == "__main__":
    unittest.main()
