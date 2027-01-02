from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

APP = "web-app-gitea"
ROLE = PROJECT_ROOT / "roles" / APP
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "actions_container.sh"
HOST = "actionshost"
INTERFACES = {"ipv4": ["198.51.100.9"], "ipv6": ["2001:db8:1::9"]}

RECAP = re.compile(r"ok=\d+\s+changed=(?P<changed>\d+)")


class Node(NamedTuple):
    """
    Args:
        runtime: the runtime the engine container reports.
        public: the public addresses the inventory names for the node.
        bridges: the addresses of container bridges the node shows.
        token: the registration token of the runner.
        answer: the status Gitea answers an API call with.
    """

    runtime: str
    public: dict[str, str]
    bridges: dict[str, list[str]]
    token: str
    answer: int


def _switched_tasks() -> list[dict]:
    """
    Returns:
        The includes of the set-up and the removal from ``02_setup.yml`` with
        their own conditions, entering the role from a play.
    """
    return [
        {
            "ansible.builtin.include_role": {
                "name": APP,
                "tasks_from": task["include_tasks"],
            },
            "when": task["when"],
        }
        for task in load_yaml_any(str(ROLE / "tasks" / "02_setup.yml"))
        if task["include_tasks"].startswith("setup/actions")
    ]


def _inventory(node: Node, services: dict) -> dict:
    """
    Args:
        node: the state of the node.
        services: the overrides of the services of the role.

    Returns:
        The inventory of one node that carries the role.
    """
    variables = {
        "ansible_connection": "local",
        "ansible_python_interpreter": sys.executable,
        "TLS_ENABLED": True,
        "DOMAIN_PRIMARY": "infinito.test",
        "SYSTEM_EMAIL_DOMAIN": "infinito.test",
        "RESOURCE_HOST_CPUS_OVERRIDE": 16,
        "RESOURCE_HOST_MEM_MB_OVERRIDE": 64000,
        "networks": {"internet": node.public},
        "NODE": {
            family: addresses + node.bridges[family]
            for family, addresses in INTERFACES.items()
        },
        "applications": {
            APP: {
                "services": services,
                "secrets": {"credentials": {"actions_registration_token": node.token}},
            }
        },
    }
    return {
        "all": {
            "hosts": {HOST: variables},
            "children": {APP: {"hosts": {HOST: {}}}},
        }
    }


class Deployment:
    """
    Args:
        work: the directory the deployment lives in, which does not exist yet.
    """

    def __init__(self, work: Path) -> None:
        self.work = work
        self.directory = work / "actions"
        self.log = work / "container.log"
        (work / "bin").mkdir(parents=True)
        (work / "roles").symlink_to(PROJECT_ROOT / "roles")
        (work / "bin" / "container").symlink_to(FAKE_CONTAINER)
        dump_yaml(
            work / "play.yml",
            [
                {
                    "hosts": "all",
                    "tasks": [
                        {
                            "ansible.builtin.include_vars": {
                                "dir": str(PROJECT_ROOT / "group_vars" / "all"),
                                "extensions": ["yml"],
                                "ignore_unknown_extensions": True,
                            }
                        },
                        {
                            "ansible.builtin.include_vars": {
                                "file": str(ROLE / ROLE_FILE_VARS_MAIN)
                            }
                        },
                        {
                            "ansible.builtin.set_fact": {
                                "cacheable": True,
                                "ansible_all_ipv4_addresses": "{{ NODE.ipv4 }}",
                                "ansible_all_ipv6_addresses": "{{ NODE.ipv6 }}",
                            }
                        },
                        {"applications_carrier": {}},
                        *_switched_tasks(),
                    ],
                }
            ],
        )

    def deploy(self, node: Node, services: dict) -> dict:
        """
        Args:
            node: the state of the node.
            services: the overrides of the services of the role.

        Returns:
            ``rc``, ``output``, the number of ``changed`` tasks, or ``None``
            without a recap, and the ``calls`` the ``container`` command got.
        """
        inventory = self.work / "inventory.yml"
        dump_yaml(inventory, _inventory(node, services))
        self.log.write_text("")
        result = subprocess.run(
            [
                str(PLAYBOOK),
                "-i",
                str(inventory),
                str(self.work / "play.yml"),
                "-e",
                json.dumps(
                    {
                        "GITEA_ACTIONS_DIR": str(self.directory),
                        "GITEA_LOCAL_CID": "gitea",
                        "GITEA_HOST_NODE": HOST,
                        "GITEA_ADMIN_BASIC_AUTH": "administrator:unit-test-only",
                    }
                ),
            ],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "PATH": f"{self.work / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_HOME": str(self.work / "ansible-home"),
                "ANSIBLE_LOCAL_TEMP": str(self.work / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(self.work / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
                "FAKE_LOG": str(self.log),
                "FAKE_RUNTIME": node.runtime,
                "FAKE_ANSWER": str(node.answer),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        recap = RECAP.search(result.stdout)
        return {
            "rc": result.returncode,
            "output": result.stdout + result.stderr,
            "changed": int(recap["changed"]) if recap else None,
            "calls": self.log.read_text().splitlines(),  # nocheck: cache-read  every deploy rewrites this log
        }

    def files(self) -> list[str]:
        return sorted(
            str(path.relative_to(self.directory))
            for path in self.directory.rglob("*")  # nocheck: project-walk  tempdir
            if path.is_file()
        )
