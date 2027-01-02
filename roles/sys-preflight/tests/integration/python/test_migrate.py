from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "sys-preflight"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
LOOKUP = """\
from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        return [variables["{fact}"]]
"""
FAKE = """\
#!{python}
import json
import sys
from pathlib import Path

base = Path("{base}")
args = sys.argv[1:]
host = json.loads((base / "host").read_text())
if args[:2] == ["network", "inspect"]:
    print(json.dumps(host["network"]))
elif args[0] == "inspect":
    print(json.dumps({name: host["endpoint"] for name in host["members"]}))
elif args[0] == "ps":
    network = next((arg[8:] for arg in args if arg.startswith("network=")), None)
    lines = host["running"] if network is None else host["members"].get(network, [])
    print("\\n".join(line.split("\\t")[0] if "--quiet" in args else line for line in lines))
elif args[:2] == ["service", "ls"]:
    print("\\n".join(host["services"]))
elif args[:2] == ["service", "inspect"]:
    print(json.dumps(host["services"][args[-1]]))
elif args[:2] == ["network", "ls"]:
    swarm = {"name=^docker_gwbridge$": "false", "name=^ingress$": "ingress"}
    print("".join(swarm.get(arg, "") for arg in args))
else:
    with (base / "calls").open("a") as calls:
        calls.write(json.dumps(args) + "\\n")
    if args[:2] == host["refuse"]:
        sys.exit("refused")
"""
STACK = "{compositions}/matomo"
COMPOSE_HOST = {
    "network": {
        "EnableIPv6": False,
        "IPAM": {"Config": [{"Subnet": "192.168.9.0/24"}]},
        "Labels": {},
        "Options": {},
    },
    "endpoint": {"Aliases": [], "IPAMConfig": None, "DriverOpts": None},
    "members": {
        "matomo": [f"app\t{STACK}", f"db\t{STACK}"],
        "baserow": [f"app\t{STACK}"],
        "gitea": ["gitea\t{compositions}/gitea"],
    },
    "running": [f"app\t{STACK}", "gitea\t{compositions}/gitea", f"db\t{STACK}"],
}


def _service(stack: str, name: str, *networks: str) -> dict[str, Any]:
    return {
        "Spec": {
            "Name": f"{stack}_{name}",
            "Labels": {"com.docker.stack.namespace": stack},
            "TaskTemplate": {"Networks": [{"Target": target} for target in networks]},
        }
    }


SWARM_HOST = {
    "network": [
        {"Id": f"{name}-id", "Name": name, "Driver": "overlay", "Scope": "swarm"}
        for name in ("matomo", "baserow", "gitea")
    ],
    "members": {},
    "running": [],
    "services": {
        "1": _service("matomo", "db", "matomo-id"),
        "2": _service("matomo", "app", "matomo-id", "baserow-id"),
        "3": _service("gitea", "app", "gitea-id"),
    },
}


def _migrate(
    tasks: str, host: dict[str, Any], refuse: list[str]
) -> tuple[int, list[list[str]]]:
    """Args:
        tasks: task file of the role's ``tasks/networks`` to play.
        host: what the fake container CLI answers.
        refuse: first two arguments of the container call that fails.

    Returns:
        The exit status of the play and every changing call the fake
        container CLI and the fake service keeper got, as argv lists.
    """
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        for folder in ("bin", "lookup_plugins", "compose"):
            (base / folder).mkdir()
        (base / "roles").symlink_to(PROJECT_ROOT / "roles")
        (base / "networks").symlink_to(ROLE / "tasks" / "networks")
        stubs = {"network_ownership": "moves", "deploy_entities": "ids"}
        if "services" in host:
            stubs["path_absolute"] = "keeper"
        for name, fact in stubs.items():
            (base / "lookup_plugins" / f"{name}.py").write_text(
                LOOKUP.replace("{fact}", fact), encoding="utf-8"
            )
        (base / "host").write_text(
            json.dumps({**host, "refuse": refuse}).replace(
                "{compositions}", str(base / "compose")
            ),
            encoding="utf-8",
        )
        fake = base / "bin" / "container"
        fake.write_text(
            FAKE.replace("{python}", sys.executable).replace("{base}", str(base)),
            encoding="utf-8",
        )
        fake.chmod(0o755)
        (base / "hosts").write_text(
            "[svc-swarm-node]\nnode ansible_connection=local\n", encoding="utf-8"
        )
        dump_yaml(
            base / "play.yml",
            [
                {
                    "hosts": "node",
                    "gather_facts": False,
                    "tasks": [{"ansible.builtin.include_tasks": f"networks/{tasks}"}],
                }
            ],
        )
        extra = {
            "moves": {
                "relocatable": {"matomo": ["10.192.9.0/24"]},
                "borrowed": {
                    "baserow": ["10.192.8.0/24"],
                    "gitea": ["10.192.7.0/24"],
                },
            },
            "ids": ["matomo"],
            "keeper": str(fake),
            "DIR_COMPOSITIONS": f"{base / 'compose'}/",
            "STACK_HOST": "node",
            "SWARM_GWBRIDGE": "docker_gwbridge",
            "SWARM_INGRESS_NETWORK": "ingress",
            "SYS_PREFLIGHT_SWARM_STATE": str(base / "host"),
            "NETWORK_IPV6_ACTIVE": False,
            "ansible_become": False,
            "ansible_python_interpreter": sys.executable,
        }
        env = {
            **os.environ,
            "PATH": f"{base / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_LOOKUP_PLUGINS": os.pathsep.join(
                [str(base / "lookup_plugins"), str(PROJECT_ROOT / "plugins" / "lookup")]
            ),
            "ANSIBLE_FILTER_PLUGINS": os.pathsep.join(
                [str(ROLE / "filter_plugins"), str(PROJECT_ROOT / "plugins" / "filter")]
            ),
            "ANSIBLE_HOME": str(base / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(base / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(base / "ansible-remote"),
        }
        result = subprocess.run(
            [
                str(PLAYBOOK),
                "-i",
                str(base / "hosts"),
                str(base / "play.yml"),
                "-e",
                json.dumps(extra),
            ],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        calls = base / "calls"
        if not calls.is_file():
            raise AssertionError(result.stdout + result.stderr)
        return result.returncode, [
            json.loads(line) for line in read_text(str(calls)).splitlines()
        ]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestMigrate(unittest.TestCase):
    def test_the_stacks_stand_still_while_their_networks_move(self) -> None:
        status, calls = _migrate("migrate.yml", COMPOSE_HOST, [])
        self.assertEqual(status, 0)
        self.assertEqual(calls[0], ["stop", "db", "app"])
        self.assertEqual(calls[-1], ["start", "db", "app"])
        self.assertEqual(
            [call for call in calls if call[:2] == ["network", "create"]],
            [
                ["network", "create", "--subnet", "10.192.9.0/24", "matomo"],
                ["network", "create", "--subnet", "10.192.8.0/24", "baserow"],
            ],
        )
        self.assertNotIn("rm", {call[0] for call in calls})

    def test_a_failed_move_starts_the_containers_again(self) -> None:
        status, calls = _migrate("migrate.yml", COMPOSE_HOST, ["network", "rm"])
        self.assertNotEqual(status, 0)
        self.assertEqual(calls[-1], ["start", "db", "app"])

    def test_the_swarm_services_are_kept_before_they_go_and_come_back(self) -> None:
        status, calls = _migrate("migrate_swarm.yml", SWARM_HOST, [])
        self.assertEqual(status, 0, calls)
        self.assertEqual(len(calls), 3, calls)
        kept, removed, restored = calls
        self.assertEqual(kept[2:4], ["save", "--moves"])
        self.assertEqual(
            json.loads(kept[4]),
            {"matomo": ["10.192.9.0/24"], "baserow": ["10.192.8.0/24"]},
        )
        self.assertEqual(sorted(kept[5:]), ["matomo_app", "matomo_db"])
        self.assertEqual(removed, ["service", "rm", *kept[5:]])
        self.assertEqual(restored[:3], [*kept[:2], "restore"])


if __name__ == "__main__":
    unittest.main()
