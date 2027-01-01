# covers: roles/sys-svc-compose/** roles/sys-svc-compose/tests/integration/python/** plugins/** utils/** group_vars/** roles/*/meta/**
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import ClassVar

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml
from utils.modes import COMPOSE, KUBERNETES, SWARM

from . import PROJECT_ROOT

RESOLVER = PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/swarm/resolve/host_cid.yml"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
CLI = Path(__file__).parent / "fixtures" / "gitea_container.sh"
CALLS = {
    "own": {"resolve_service_key": "gitea", "resolve_compose_cid": "gitea"},
    "service": {
        "resolve_service_key": "keycloak",
        "resolve_service_name": "keycloak.web-app-keycloak.svc",
        "resolve_compose_cid": "keycloak",
    },
    "pod": {
        "resolve_service_key": "mastodon",
        "resolve_service_name": "",
        "resolve_compose_cid": "web-app-mastodon/mastodon",
    },
    "swarm_name": {
        "resolve_service_key": "postgres",
        "resolve_service_name": "postgres_postgres",
        "resolve_compose_cid": "postgres",
    },
    "consumed": {
        "resolve_service_key": "redis",
        "resolve_service_name": "",
        "resolve_compose_cid": "redis",
    },
}


def _call(name: str) -> dict:
    prefix = name.upper()
    return {
        "name": f"call {name}",
        "block": [
            {
                "ansible.builtin.include_tasks": "{{ resolver }}",
                "vars": {**CALLS[name], "resolve_output_prefix": prefix},
            },
            {
                "ansible.builtin.set_fact": {
                    f"{name}_outcome": [
                        f"{{{{ {prefix}_HOST_NODE }}}}",
                        f"{{{{ {prefix}_LOCAL_CID }}}}",
                    ]
                }
            },
        ],
        "rescue": [
            {
                "ansible.builtin.set_fact": {
                    f"{name}_outcome": "{{ ansible_failed_result.msg }}"
                }
            }
        ],
    }


def _play(calls: tuple[str, ...]) -> list[dict]:
    outcomes = ", ".join(f"'{name}': {name}_outcome" for name in calls)
    return [
        {
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "tasks": [
                *(_call(name) for name in calls),
                {
                    "ansible.builtin.copy": {
                        "dest": "{{ out }}",
                        "mode": "0644",
                        "content": f"{{{{ {{{outcomes}}} | to_json }}}}",
                    }
                },
            ],
        }
    ]


def _run(root: Path, mode: str, calls: tuple[str, ...]) -> dict:
    """
    Args:
        root: the scratch folder with ``roles`` in it.
        mode: the deployment mode of the play.
        calls: the names of ``CALLS`` to run.

    Returns:
        Per call the node and the target it resolved, or the message it failed
        with.
    """
    base = root / mode
    (base / "bin").mkdir(parents=True)
    for name in ("container", "docker"):
        (base / "bin" / name).symlink_to(CLI)
    play, out = root / f"{mode}.yml", base / "outcome.json"
    dump_yaml(play, _play(calls))
    variables = {
        "resolver": str(RESOLVER),
        "out": str(out),
        "application_id": "web-app-gitea",
        "DEPLOYMENT_MODE": mode,
        "IS_SWARM_MODE": mode == SWARM,
        "IS_KUBERNETES_MODE": mode == KUBERNETES,
        "IS_CLUSTER_MODE": mode != COMPOSE,
        "STACK_HOST": "stack-host",
        "ansible_become": False,
        "ansible_connection": "local",
        "ansible_python_interpreter": sys.executable,
    }
    done = subprocess.run(
        [str(PLAYBOOK), "-i", "localhost,", str(play), "-e", json.dumps(variables)],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            "PATH": f"{base / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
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
class TestHostCidModes(unittest.TestCase):
    pods: ClassVar[dict] = {}
    swarm: ClassVar[dict] = {}
    compose: ClassVar[dict] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "roles").symlink_to(PROJECT_ROOT / "roles")
            with ThreadPoolExecutor() as pool:
                pods = pool.submit(_run, root, KUBERNETES, tuple(CALLS))
                swarm = pool.submit(_run, root, SWARM, ("own",))
                compose = pool.submit(
                    _run, root, COMPOSE, ("own", "service", "swarm_name")
                )
            cls.pods, cls.swarm = pods.result(), swarm.result()
            cls.compose = compose.result()

    def test_the_own_service_becomes_its_pod_on_the_host_with_kubectl(self) -> None:
        self.assertEqual(["stack-host", "web-app-gitea/gitea"], self.pods["own"])

    def test_the_service_of_another_role_is_reached_by_its_address(self) -> None:
        self.assertEqual(
            ["stack-host", "keycloak.web-app-keycloak.svc"], self.pods["service"]
        )

    def test_a_pod_the_caller_already_names_is_kept(self) -> None:
        self.assertEqual(["stack-host", "web-app-mastodon/mastodon"], self.pods["pod"])

    def test_the_name_of_a_swarm_service_stops_with_what_is_missing(self) -> None:
        self.assertIn("postgres_postgres", self.pods["swarm_name"])
        self.assertIn("container_address", self.pods["swarm_name"])

    def test_a_service_the_role_only_uses_stops_with_what_is_missing(self) -> None:
        self.assertIn("web-app-gitea runs no container 'redis'", self.pods["consumed"])
        self.assertIn("container_address", self.pods["consumed"])

    def test_swarm_still_resolves_the_node_and_the_id_of_the_task(self) -> None:
        self.assertEqual(["worker-1", "0123456789ab"], self.swarm["own"])

    def test_compose_still_takes_what_the_caller_names(self) -> None:
        self.assertEqual(
            {
                "own": ["localhost", "gitea"],
                "service": ["localhost", "keycloak"],
                "swarm_name": ["localhost", "postgres"],
            },
            self.compose,
        )


if __name__ == "__main__":
    unittest.main()
