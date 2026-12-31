from __future__ import annotations

import grp
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import only_roles, run_plays, write_inventory
from tests.utils.wazuh.files import now
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TASKS_MAIN

from . import PROJECT_ROOT

FIXTURES = Path(__file__).parent / "fixtures"
ROLE, APPLICATION = "sys-svc-wazuh-agent", "web-app-wazuh"
CHECKER, SERVICE = "sys-ctl-hlth-wazuh-agent", "sys-service"
HOST, MANAGER = "node-2", "node-1"
ADDRESSES = {HOST: "192.0.2.9", MANAGER: "192.0.2.8"}
CONTAINER, INDEXER = "manager-of-the-test", "indexer-of-the-test"
ACCOUNT, NO_ACCOUNT = grp.getgrgid(os.getegid()).gr_name, "infinito-no-such-account"
AGENT_PORT, API_PORT = 8699, 4321
JOIN = {"ansible.builtin.include_role": {"name": ROLE}}
CHECK = {"ansible.builtin.include_role": {"name": ROLE, "tasks_from": "check.yml"}}
PROGRAMS = {
    "apt-get": "_apt_get.py",
    "container": "_container.py",
    "curl": "_host.py",
    "dpkg": "dpkg.sh",
    "journalctl": "_host.py",
    "logger": "_host.py",
    "nft": "_nft.py",
    "python": "python.sh",
    "resolve-container-id": "resolve_container_id.sh",
    "systemctl": "_systemctl.py",
    "systemd-escape": "_host.py",
}
ACTIONS = {"copy": "_copy.py", "package_install": "_package_install.py"}
SETTINGS = load_yaml_any(str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES))
READ = (
    *(ROLE, APPLICATION, CHECKER, "svc-net-firewall", "svc-net-wireguard"),
    *("sys-service", "sys-service-terminator", "web-app-matomo", "web-app-pixelfed"),
    *SETTINGS["svc-wazuh-agent"]["watch"]["powers"],
)
RECAP_LINE = re.compile(rf"^{HOST}\s.*changed=(\d+)", re.MULTILINE)
LOGGING = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/22_logging.yml"))
FIELD = re.sub(r"\W", "_", LOGGING["DOCKER_LOG_LABEL"].upper())


class RolePlay(unittest.TestCase):
    family, distribution = "Debian", "Debian"
    version = "5.0.0"
    steps = (JOIN, CHECK)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.home = self.work / "ossec"
        self.scripts = self.work / "scripts"
        self.relay = self.scripts / "wazuh-relay"
        self.watch = self.scripts / "wazuh-watch"
        self.watched = self.work / "watched"
        self.checker = self.scripts / CHECKER
        self.units = self.work / "units"
        self.units.mkdir()
        self.sources = self.work / "wazuh.sources"
        self.purges = self.work / "purges"
        self.journal = self.work / "journal"
        self.journal.write_text("")
        self.names: dict[str, list] = {}
        self.variables: dict = {}
        self.compositions = self.work / "compose"
        self.instance = self.compositions / entity_name(APPLICATION)
        self.groups = {APPLICATION: [MANAGER]}
        self.applications: dict = {}
        self.addresses = dict(ADDRESSES)
        self.ports = dict.fromkeys(ADDRESSES, AGENT_PORT)
        self.replaced = {"WAZUH_AGENT_SOURCE_FILES": [str(self.sources)]}
        for name in ("group_vars", "tasks"):
            (self.work / name).symlink_to(PROJECT_ROOT / name)
        self.few = only_roles(self.work, *READ)
        self._roles()
        for host in ADDRESSES:
            self._programs(host)
        actions = self.work / "actions"
        actions.mkdir()
        for action, source in ACTIONS.items():
            (actions / f"{action}.py").symlink_to(FIXTURES / source)
        (self.instance / "certs").mkdir(parents=True)
        self.authority_key()
        self.authority()
        self.hold()

    def _roles(self) -> None:
        roles = self.work / "roles"
        roles.mkdir()
        for role in (PROJECT_ROOT / "roles").iterdir():
            if role.name != SERVICE:
                (roles / role.name).symlink_to(role)
        service = roles / SERVICE
        (service / ROLE_FILE_TASKS_MAIN).parent.mkdir(parents=True)
        for part in (PROJECT_ROOT / "roles" / SERVICE).iterdir():
            if part.name != "tasks":
                (service / part.name).symlink_to(part)
        shutil.copy(FIXTURES / "service.yml", service / ROLE_FILE_TASKS_MAIN)

    def _programs(self, host: str) -> None:
        folder = self.work / "nodes" / host
        folder.mkdir(parents=True)
        for name, source in PROGRAMS.items():
            shutil.copy(FIXTURES / source, folder / name)
            (folder / name).chmod(0o755)

    def _openssl(self, *args: str) -> None:
        subprocess.run(
            ["openssl", *args], cwd=self.work, capture_output=True, check=True
        )

    def authority_key(self) -> None:
        self._openssl("genrsa", "-out", "authority.key", "2048")

    def authority(self) -> None:
        self._openssl(
            *("req", "-x509", "-key", "authority.key", "-subj", "/CN=authority"),
            *("-out", str(self.instance / "certs/root-ca.pem")),
        )

    def hold(self) -> None:
        self.write(
            {
                "manager": {
                    "host": MANAGER,
                    "container": CONTAINER,
                    "names": [MANAGER],
                    "api_port": API_PORT,
                    "agents": [{"id": "900", "name": MANAGER, "status": "active"}],
                    "tokens": [],
                    "spent": [],
                    "deaf": False,
                    "forgetful": False,
                    "silent": 0,
                    "certificate_faults": [],
                    "orders": [],
                },
                "lock": {"seconds": 0},
                "firewall": {
                    "table": "infinito_web_app_wazuh",
                    "port": AGENT_PORT,
                    "agents_ipv4": ["127.0.0.1", *ADDRESSES.values()],
                    "agents_ipv6": ["::1"],
                },
                "unit": {
                    "installed": False,
                    "active": False,
                    "enabled": False,
                    "broken": False,
                    "mute": False,
                    "obeyed": [],
                },
                "files_of_root": [],
                "units": {},
                "indexer": {"container": INDEXER, "blind": [], "code": 200},
                "containers": {},
                "markers": [],
                "packages": {},
                "calls": [],
            }
        )

    def world(self) -> dict:
        return json.loads(now(self.work / "world.json"))

    def write(self, world: dict) -> None:
        (self.work / "world.json").write_text(json.dumps(world))

    def set(self, part: str, **given: object) -> None:
        """
        Args:
            part: the part of the world that changes.
            given: what differs in it from now on.
        """
        world = self.world()
        world[part].update(given)
        self.write(world)

    def run_container(self, application: str, host: str = HOST) -> None:
        """
        Args:
            application: the application of a container that now runs, with a
                journal that keeps its lines.
            host: where it runs.
        """
        copy = [sys.executable, FIXTURES / "_journald.py"]
        journald = subprocess.Popen(
            [*copy, self.journal, FIELD, application], stdin=subprocess.PIPE
        )
        program = subprocess.Popen(["sleep", "600"], stdout=journald.stdin)
        self.addCleanup(journald.wait)
        self.addCleanup(journald.stdin.close)
        self.addCleanup(program.wait)
        self.addCleanup(program.kill)
        held = self.world()["containers"]
        mine = held.setdefault(host, {})
        mine[f"{application}-{len(mine)}"] = {
            "pid": program.pid,
            "application": application,
        }
        self.set("containers", **held)

    def calls(self) -> list[str]:
        """
        Returns:
            What changed on the hosts and who was asked, since the last call of
            this method.
        """
        world = self.world()
        self.write({**world, "calls": []})
        return world["calls"]

    def _hosts(self, settings: dict) -> dict[str, dict]:
        return {
            host: {
                "ansible_host": address,
                "ansible_python_interpreter": f"{self.work}/nodes/{host}/python",
                "applications": self._applications(host, settings),
            }
            for host, address in self.addresses.items()
        }

    def _applications(self, host: str, settings: dict) -> dict[str, dict]:
        manager = {
            "name": CONTAINER,
            "version": self.version,
            "ports": {"internal": {"api": API_PORT}},
        }
        wazuh = {"ports": {"public": {"api": self.ports[host]}}}
        agent = {
            "wait": {"retries": 2, "delay": 0},
            "marker": {"rounds": 2, "tries": 2},
            **settings,
        }
        services = {"wazuh": wazuh, "manager": manager, "indexer": {"name": INDEXER}}
        return {
            **self.applications,
            APPLICATION: {"services": services},
            ROLE: {"services": {"svc-wazuh-agent": agent}},
        }

    def _tasks(self) -> list[dict]:
        facts = {
            "os_family": self.family,
            "distribution": self.distribution,
            "cacheable": True,
        }
        carrier = {"applications_carrier": {}}
        return [{"ansible.builtin.set_fact": facts}, carrier, *self.steps]

    def _variables(self, settings: dict) -> dict:
        removes = settings.get("state") == "absent"
        return {
            "ansible_become": False,
            "MASK_CREDENTIALS_IN_LOGS": True,
            "WAZUH_AGENT_HOME": str(self.home),
            "run_once_sys_ctl_alm_compose": True,
            "DIR_SCRIPTS_SYSTEMCTL": str(self.scripts),
            "DIR_SYSTEM_SERVICE": str(self.units),
            "DIR_METRICS_TEXTFILE": str(self.work / "metrics"),
            "WAZUH_AGENT_RELAY_RUNTIME": str(self.work / "runtime"),
            "WAZUH_AGENT_WATCH_STATE_DIR": str(self.watched),
            "WAZUH_AGENT_UNIT_DIR": str(self.units),
            "WAZUH_AGENT_ACCOUNT": NO_ACCOUNT if removes else ACCOUNT,
            "DIR_COMPOSITIONS": f"{self.compositions}/",
            "BIN_RESOLVE_CONTAINER_ID": str(
                self.work / "nodes" / MANAGER / "resolve-container-id"
            ),
            "FIREWALL_FRAGMENT_DIR": str(self.work),
            **self.replaced,
            **self.variables,
        }

    def play(self, *options: str, **settings: object) -> tuple[bool, str]:
        """
        Args:
            options: more options of ``ansible-playbook``.
            settings: what differs from the settings of the role.

        Returns:
            Whether the play is green, and all it printed.
        """
        write_inventory(self.work, self.groups, self._hosts(settings))
        host = {"containers": {}, "fields": {}, "names": self.names}
        (self.work / "host.json").write_text(json.dumps(host))
        play = {
            "hosts": HOST,
            "gather_facts": False,
            "any_errors_fatal": True,
            "tasks": self._tasks(),
        }
        return run_plays(
            self.work,
            [play],
            self._variables(settings),
            *("-vv", *options),
            PYTHONPATH=f"{PROJECT_ROOT}:{FIXTURES}",
            ANSIBLE_ACTION_PLUGINS=f"{self.work}/actions:{PROJECT_ROOT}/plugins/action",
            FAKE_ADDRESS=ADDRESSES[HOST],
            FAKE_AUTH=str(FIXTURES / "_wazuh_agent_auth.py"),
            FAKE_DPKG=str(self.purges),
            FAKE_FIELD=FIELD,
            FAKE_HOME=str(self.home),
            FAKE_HOST=str(self.work / "host.json"),
            FAKE_JOURNAL=str(self.journal),
            FAKE_PYTHON=sys.executable,
            FAKE_UNITS=str(self.units),
            FAKE_WORLD=str(self.work / "world.json"),
            **self.few,
        )

    def deploy(self, *options: str, **given: object) -> str:
        green, output = self.play(*options, **given)
        self.assertTrue(green, output)
        return output

    def assert_red_by_name(self, **given: object) -> str:
        green, output = self.play(**given)
        self.assertFalse(green, output)
        self.assertIn(f"{HOST} has no active Wazuh agent", output)
        return output

    def changes(self, output: str) -> int:
        return int(RECAP_LINE.search(output)[1])

    def listed(self, name: str) -> list[str]:
        agents = self.world()["manager"]["agents"]
        return [agent["id"] for agent in agents if agent["name"] == name]

    def key(self) -> str:
        return now(self.home / "etc/client.keys").split()[3]
