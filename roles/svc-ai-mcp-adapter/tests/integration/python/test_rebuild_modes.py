# covers: roles/svc-ai-mcp-adapter/tasks/rebuild.yml roles/sys-svc-compose/handlers/** roles/web-app-gitea/meta/** plugins/lookup/config.py group_vars/**
"""A staged adapter reaches the handlers that start it, in every deployment mode."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.applications.mcp_bearer import adapter_providers

ROLES = PROJECT_ROOT / "roles"
REBUILD = ROLES / "svc-ai-mcp-adapter/tasks/rebuild.yml"
HANDLERS = ROLES / "sys-svc-compose/handlers"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
PROVIDER = "web-app-gitea"
MODES = (COMPOSE, SWARM, KUBERNETES)


def _topics(handler: dict[str, Any]) -> list[str]:
    listen = handler["listen"]
    return [listen] if isinstance(listen, str) else listen


def _handlers(mode: str) -> list[dict[str, Any]]:
    """
    Args:
        mode: the deployment mode.

    Returns:
        The handlers a deploy of this mode has: those of every mode, then its own.
    """
    every = load_yaml_any(str(HANDLERS / "main.yml"))
    return [
        *(handler for handler in every if "listen" in handler),
        *load_yaml_any(str(HANDLERS / f"{mode}.yml")),
    ]


def _listening(mode: str, topic: str) -> list[int]:
    return [
        index
        for index, handler in enumerate(_handlers(mode))
        if topic in _topics(handler)
    ]


def _play(mode: str, out: Path) -> dict[str, Any]:
    """
    Args:
        mode: the deployment mode.
        out: the file that receives what the rebuild reached.

    Returns:
        A play that runs the rebuild with the topics of the shipped handlers of
        this mode. Each handler only notes its place in the file.
    """
    reached = f"reached_{mode}"
    return {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "vars": {
            "application_id": PROVIDER,
            "DEPLOYMENT_MODE": mode,
            "IS_COMPOSE_MODE": mode == COMPOSE,
            "IS_SWARM_MODE": mode == SWARM,
            "IS_KUBERNETES_MODE": mode == KUBERNETES,
            "IS_CLUSTER_MODE": mode != COMPOSE,
        },
        "tasks": [
            {"ansible.builtin.include_tasks": str(REBUILD)},
            {"ansible.builtin.meta": "flush_handlers"},
            {
                "ansible.builtin.copy": {
                    "dest": str(out),
                    "mode": "0644",
                    "content": "{{ {'reached': "
                    + reached
                    + " | default([]), 'queued': compose_service_up_targets"
                    " | default([])} | to_json }}",
                }
            },
        ],
        "handlers": [
            {
                "name": f"{mode} {index}",
                "ansible.builtin.set_fact": {
                    reached: f"{{{{ {reached} | default([]) + [{index}] }}}}"
                },
                "listen": _topics(handler),
            }
            for index, handler in enumerate(_handlers(mode))
        ],
    }


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRebuildModes(unittest.TestCase):
    seen: ClassVar[dict[str, dict[str, Any]]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = {mode: root / f"{mode}.json" for mode in MODES}
            dump_yaml(root / "play.yml", [_play(*item) for item in files.items()])
            done = subprocess.run(
                [str(PLAYBOOK), "-i", "localhost,", str(root / "play.yml")],
                cwd=str(PROJECT_ROOT),
                env={
                    **os.environ,
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_HOME": str(root / "ansible-home"),
                    "ANSIBLE_LOCAL_TEMP": str(root / "ansible-local"),
                    "ANSIBLE_REMOTE_TEMP": str(root / "ansible-remote"),
                    "ANSIBLE_NOCOLOR": "1",
                },
                capture_output=True,
                text=True,
                check=False,
            )
            if done.returncode:
                raise AssertionError(done.stdout + done.stderr)
            cls.seen = {
                mode: json.loads(read_text(str(path))) for mode, path in files.items()
            }

    def test_a_cluster_builds_and_applies_the_stack_of_the_provider(self) -> None:
        for mode in (SWARM, KUBERNETES):
            with self.subTest(mode):
                expected = _listening(mode, "compose-up")
                self.assertTrue(expected)
                self.assertEqual(expected, self.seen[mode]["reached"])

    def test_compose_starts_the_adapter_alone(self) -> None:
        expected = _listening(COMPOSE, "compose-service-up")
        self.assertTrue(expected)
        self.assertEqual(expected, self.seen[COMPOSE]["reached"])
        self.assertEqual(
            [adapter_providers()[PROVIDER]["endpoint"]["service_key"]],
            self.seen[COMPOSE]["queued"],
        )


if __name__ == "__main__":
    unittest.main()
