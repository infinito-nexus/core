# covers: roles/sys-svc-container/files/python/container_kubernetes.py roles/sys-svc-container/files/python/container_kubernetes_input.py roles/sys-svc-container/files/shell/container_kubernetes.sh roles/sys-svc-container/files/shell/container_kubernetes_input.sh roles/sys-svc-container/tasks/00_core.yml roles/sys-svc-container/files/python/container.py plugins/lookup/container_address.py utils/roles/pod.py roles/web-app-wordpress/tasks/07_manager_ops.yml roles/web-app-wordpress/tasks/02_install.yml roles/svc-prx-openresty/handlers/reload.yml roles/svc-prx-openresty/handlers/restart.yml roles/svc-dns-knot/tasks/00_core.yml roles/web-app-mailu/tasks/10_oidc_refresh.yml roles/web-svc-seaweedfs/tasks/utils/bucket/list.yml roles/web-app-moodle/tasks/03_ownership.yml roles/web-app-proxmox/tasks/00_core.yml roles/web-app-hermes/tasks/utils/mcp.yml
"""Tasks of roles, unchanged, reach the pod the container_address lookup names."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from jinja2 import ChainableUndefined, Environment

from plugins.lookup.container_address import LookupModule
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MCP

from ._installed import install

if TYPE_CHECKING:
    from collections.abc import Iterator

KUBECTL = Path(__file__).with_name("fixtures") / "call_site_kubectl.sh"
EVERY_SERVER = "svc-prx-openresty"
STATUS = {
    "observedGeneration": 1,
    "replicas": 1,
    "updatedReplicas": 1,
    "availableReplicas": 1,
}
PODS = [
    {
        "metadata": {"name": name},
        "status": {"containerStatuses": [{"state": {"running": {}}}]},
    }
    for name in ("on-server-a", "on-server-b")
]
GIVEN = "value-of-the-input"
SHELL_KEYS = ("ansible.builtin.shell", "shell")
COMMAND_KEYS = ("ansible.builtin.command", "command")


class Site(NamedTuple):
    path: str
    part: str
    role: str
    service: str
    verb: str


SITES = (
    Site(
        "web-app-wordpress/tasks/07_manager_ops.yml",
        "cat /proc/1/comm",
        "web-app-wordpress",
        "wordpress",
        "exec",
    ),
    Site(
        "web-app-wordpress/tasks/02_install.yml",
        "-e WP_ADMIN_PASSWORD",
        "web-app-wordpress",
        "wordpress",
        "exec",
    ),
    Site(
        "svc-prx-openresty/handlers/reload.yml",
        "openresty -s reload",
        "svc-prx-openresty",
        "openresty",
        "exec",
    ),
    Site(
        "svc-prx-openresty/handlers/restart.yml",
        "container logs --tail=200",
        "svc-prx-openresty",
        "openresty",
        "logs",
    ),
    Site(
        "svc-dns-knot/tasks/00_core.yml",
        "container inspect --type container",
        "svc-dns-knot",
        "knot",
        "get",
    ),
    Site(
        "web-app-mailu/tasks/10_oidc_refresh.yml",
        "container restart",
        "web-app-mailu",
        "admin",
        "rollout restart",
    ),
    Site(
        "web-svc-seaweedfs/tasks/utils/bucket/list.yml",
        "| container exec -i",
        "web-svc-seaweedfs",
        "seaweedfs",
        "exec",
    ),
    Site(
        "web-app-moodle/tasks/03_ownership.yml",
        "-type f ! -perm 0660",
        "web-app-moodle",
        "moodle",
        "exec",
    ),
    Site(
        "web-app-proxmox/tasks/00_core.yml",
        "container inspect --type container -f",
        "web-app-proxmox",
        "proxmox",
        "get",
    ),
    Site(
        f"web-app-hermes/{ROLE_FILE_TASKS_MCP}",
        "container exec",
        "web-app-hermes",
        "hermes",
        "exec",
    ),
)


def workload(site: Site) -> dict[str, Any]:
    return {
        "kind": "DaemonSet" if site.role == EVERY_SERVER else "Deployment",
        "metadata": {
            "generation": 1,
            "name": site.service,
            "namespace": site.role,
        },
        "spec": {"replicas": 1, "selector": {"matchLabels": {"a": "label"}}},
        "status": STATUS,
    }


def places(site: Site) -> list[str]:
    """
    Args:
        site: where a role calls the wrapper.

    Returns:
        What kubectl has to be pointed at, one entry per call.
    """
    if site.role != EVERY_SERVER:
        return [f"deployment/{site.service}"]
    if site.verb != "exec":
        return [f"daemonset/{site.service}"]
    return [f"pod/{pod['metadata']['name']}" for pod in PODS]


def tasks(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, list):
        for item in node:
            yield from tasks(item)
    elif isinstance(node, dict):
        yield node
        for key in ("block", "rescue", "always"):
            yield from tasks(node.get(key))


def command_of(site: Site) -> tuple[str, bool]:
    """
    Args:
        site: where a role calls the wrapper.

    Returns:
        The text of the first task with that part, and whether a shell runs it.
    """
    for task in tasks(load_yaml_any(str(PROJECT_ROOT / "roles" / site.path))):
        for key in (*SHELL_KEYS, *COMMAND_KEYS):
            given = task.get(key)
            text = given.get("cmd") if isinstance(given, dict) else given
            if isinstance(text, str) and site.part in text:
                return text, key in SHELL_KEYS
    raise AssertionError(f"{site.path} holds no task with {site.part!r}")


def address(role: str, service: str) -> str:
    applications = {role: {"services": {service: {"name": "a-container"}}}}
    with mock.patch("plugins.lookup.container_address.lookup_loader") as loader:
        loader.get.return_value = mock.MagicMock(run=lambda *_a, **_k: [applications])
        lookup = LookupModule()
        lookup._loader = mock.MagicMock()
        variables = {"DEPLOYMENT_MODE": "kubernetes", "application_id": role}
        return lookup.run([role, service], variables=variables)[0]


def rendered(text: str, site: Site) -> str:
    target = address(site.role, site.service)

    class Variable(ChainableUndefined):
        def __str__(self) -> str:
            name = self._undefined_name or ""
            return target if name.endswith("_ADDRESS") else "value"

    environment = Environment(undefined=Variable)  # noqa: S701  renders a shell command, no HTML
    environment.filters["quote"] = lambda value: shlex.quote(str(value))
    environment.globals["lookup"] = lambda name, *_a, **_k: (
        target if name == "container_address" else "value"
    )
    return environment.from_string(text).render()


class TestCallSites(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        install(self.folder)
        (self.folder / "kubectl").write_text(read_text(str(KUBECTL)))
        (self.folder / "kubectl").chmod(0o755)
        (self.folder / "pods.json").write_text(json.dumps({"items": PODS}))

    def calls(self, site: Site) -> list[str]:
        text, in_shell = command_of(site)
        command = rendered(text, site)
        log = self.folder / "kubectl.log"
        log.write_text("")
        answer = self.folder / f"deployment/{site.service}.json"
        answer.parent.mkdir(exist_ok=True)
        answer.write_text(json.dumps(workload(site)))
        done = subprocess.run(
            ["bash", "-c", command] if in_shell else shlex.split(command),
            input=f"{GIVEN}\n",
            capture_output=True,
            check=False,
            timeout=30,
            text=True,
            env={
                "PATH": f"{self.folder}:{os.environ['PATH']}",
                "KUBECTL_LOG": str(log),
                "KUBECTL_ANSWERS": str(self.folder),
            },
        )
        self.assertNotIn("[container]", done.stderr)
        text = log.read_text()  # nocheck: cache-read  the test writes it anew
        return text.splitlines()

    def test_an_unchanged_task_reaches_the_pod(self) -> None:
        for site in SITES:
            with self.subTest(f"{site.path}: {site.part}"):
                calls = self.calls(site)
                self.assertTrue(calls, "the task never reached the cluster")
                self.assertNotIn(GIVEN, "".join(calls))
                done = [call for call in calls if call.startswith(site.verb)]
                self.assertEqual(len(places(site)), len(done), calls)
                for place, call in zip(places(site), done, strict=True):
                    self.assertIn(f"--namespace {site.role} {place} ", call)


if __name__ == "__main__":
    unittest.main()
