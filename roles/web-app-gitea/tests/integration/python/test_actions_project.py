# covers: roles/web-app-gitea/** roles/svc-virt-kata/** group_vars/** plugins/** utils/** roles/*/meta/networks.yml
from __future__ import annotations

import copy
import hashlib
import ipaddress
import json
import shutil
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar
from urllib.parse import urlsplit

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.meta.scan import iter_subnets
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._actions_deployment import INTERFACES, PLAYBOOK, ROLE, Deployment, Node
from ._proxy_rules import ProxyRules

if TYPE_CHECKING:
    from collections.abc import Callable

TOKEN = "UnitTestRegistrationToken" * 2
PUBLIC = {"ip4": "203.0.113.7", "ip6": "2001:db8::7"}
MOVED = {"ip4": "203.0.113.8", "ip6": "2001:db8::8"}
BRIDGES = {"ipv4": ["192.168.246.1"], "ipv6": ["fe80::42"]}

ENGINE = "actions-engine"
RUNNER = "actions-runner"
EGRESS = "actions-egress"
SHARED_NAMESPACES = ("network_mode", "pid", "ipc", "userns_mode", "cgroup")
LIMITS = ("cpus", "mem_limit", "pids_limit")
DISK = "dev.gvisor.spec.mount.engine.options"
METADATA = ("169.254.169.254", "100.100.100.200", "fd00:ec2::254")

ON = {"gitea": {"actions": {"enabled": True}}}
OFF = {"gitea": {"actions": {"enabled": False}}}
CHANGED = {
    "gitea": {"actions": {"enabled": True, "timeout": "90m"}},
    "actions-job": {"image": "registry.example/mirror/runner-images"},
}


FRESH = Node("runsc", PUBLIC, {"ipv4": [], "ipv6": []}, TOKEN, 204)
DEPLOYED = FRESH._replace(bridges=BRIDGES)
RENEWED = FRESH._replace(token=TOKEN[::-1])
UNSAFE = FRESH._replace(runtime="runc", public=MOVED)
REFUSED = FRESH._replace(answer=403)


def _mounts(service: dict) -> list[Path]:
    return [Path(volume.split(":")[0]) for volume in service.get("volumes", [])]


def _shows(mount: Path, secret: Path) -> bool:
    return secret.is_relative_to(mount) or mount.is_relative_to(secret)


def _lacks(key: str) -> Callable[[dict], bool]:
    return lambda service: not service.get(key)


SERVICE_FINDINGS: dict[str, Callable[[dict], object]] = {
    "is privileged": lambda service: service.get("privileged"),
    "holds every capability": lambda service: "ALL" in service.get("cap_add", []),
    "shares a namespace of the host": lambda service: any(
        service.get(key) == "host" for key in SHARED_NAMESPACES
    ),
    "publishes a port": lambda service: service.get("ports"),
    "reads an env file of the platform": lambda service: service.get("env_file"),
    **{f"has no {key}": _lacks(key) for key in LIMITS},
}


ENGINE_FINDINGS: dict[str, Callable[[dict], object]] = {
    "runs under the shared kernel": lambda engine: (
        engine.get("runtime") in (None, "runc")
    ),
    "may use swap beyond its memory": lambda engine: (
        engine.get("memswap_limit") != engine.get("mem_limit")
    ),
    "may fill the disk of the host": lambda engine: (
        "size=" not in engine["annotations"][DISK]
    ),
}


JOB_FINDINGS: dict[str, Callable[[dict], object]] = {
    "is privileged": lambda config: config["container"].get("privileged"),
    "may mount a path": lambda config: config["container"].get("valid_volumes"),
    "gets the socket of the engine": lambda config: (
        config["container"].get("docker_host") != "-"
    ),
    "shares the limits of the engine with another job": lambda config: (
        config["runner"].get("capacity") != 1
    ),
    "has no time limit": lambda config: not config["runner"].get("timeout"),
}


def _matching(
    services: dict[str, dict], findings: dict[str, Callable[[dict], object]]
) -> list[str]:
    return [
        f"{name} {finding}"
        for name, service in services.items()
        for finding, holds in findings.items()
        if holds(service)
    ]


def isolation_findings(
    project: dict, directory: Path, secrets: list[Path]
) -> list[str]:
    """
    Args:
        project: the rendered compose file.
        directory: the only directory of the host the project may mount from.
        secrets: the paths in there only the runner may see.

    Returns:
        One line per way a job could leave the runner project.
    """
    services = project["services"]
    closed = {
        name for name, spec in project["networks"].items() if spec.get("internal")
    }
    behind_the_proxy = {name: services[name] for name in services if name != EGRESS}
    without_the_runner = {name: services[name] for name in services if name != RUNNER}
    return [
        *_matching(services, SERVICE_FINDINGS),
        *_matching(
            services,
            {
                "mounts a path outside the project": lambda service: any(
                    not mount.is_relative_to(directory) for mount in _mounts(service)
                )
            },
        ),
        *_matching(
            behind_the_proxy,
            {
                "leaves without the proxy": lambda service: (
                    set(service["networks"]) - closed
                )
            },
        ),
        *_matching(
            without_the_runner,
            {
                "sees a secret of the runner": lambda service: any(
                    _shows(mount, secret)
                    for mount in _mounts(service)
                    for secret in secrets
                )
            },
        ),
        *_matching({ENGINE: services[ENGINE]}, ENGINE_FINDINGS),
    ]


def _change(project: dict, service: str, **values) -> dict:
    planted = copy.deepcopy(project)
    planted["services"][service].update(values)
    return planted


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestActionsProject(unittest.TestCase):
    stages: ClassVar[dict[str, dict]] = {}
    files: ClassVar[dict[str, list[str]]] = {}
    project: ClassVar[dict] = {}
    changed: ClassVar[dict] = {}
    renewed: ClassVar[dict] = {}
    moved: ClassVar[dict] = {}
    proxy: ClassVar[ProxyRules]
    job: ClassVar[dict] = {}
    engine_script: ClassVar[str]
    token_mode: ClassVar[int]
    directory: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        work = Path(tempfile.mkdtemp(prefix="gitea-actions-"))
        cls.addClassCleanup(shutil.rmtree, work, ignore_errors=True)
        with ThreadPoolExecutor(max_workers=2) as chains:
            for chain in [
                chains.submit(cls._switch_on_and_off, work / "used"),
                chains.submit(cls._never_run, work / "unused"),
            ]:
                chain.result()

    @classmethod
    def _stage(
        cls, deployment: Deployment, name: str, node: Node, services: dict
    ) -> None:
        cls.stages[name] = deployment.deploy(node, services)
        cls.files[name] = deployment.files()

    @staticmethod
    def _project(deployment: Deployment) -> dict:
        rendered = deployment.directory / "compose.yml"
        return load_yaml_str(
            rendered.read_text()  # nocheck: cache-read  every deploy renders this file again
        )

    @classmethod
    def _switch_on_and_off(cls, work: Path) -> None:
        deployment = Deployment(work)
        cls.directory = deployment.directory
        cls._stage(deployment, "on", FRESH, ON)
        cls.project = cls._project(deployment)
        cls.proxy = ProxyRules(read_text(str(cls.directory / "squid.conf")))
        cls.job = load_yaml_str(read_text(str(cls.directory / "config.yaml")))
        cls.engine_script = read_text(str(cls.directory / "engine.sh"))
        cls.token_mode = (cls.directory / "registration-token").stat().st_mode
        cls._stage(deployment, "again", DEPLOYED, ON)
        cls._stage(deployment, "changed", DEPLOYED, CHANGED)
        cls.changed = cls._project(deployment)
        cls._stage(deployment, "off", DEPLOYED, OFF)

    @classmethod
    def _never_run(cls, work: Path) -> None:
        deployment = Deployment(work)
        cls._stage(deployment, "never on", FRESH, OFF)
        cls._stage(deployment, "new token", RENEWED, ON)
        cls.renewed = cls._project(deployment)
        cls._stage(deployment, "shared kernel", UNSAFE, ON)
        cls.moved = cls._project(deployment)
        cls._stage(deployment, "off while Gitea refuses", REFUSED, OFF)
        state = deployment.directory / "state"
        state.mkdir(parents=True, exist_ok=True)
        (state / ".runner").write_text("")
        cls._stage(deployment, "off after a broken write", FRESH, OFF)

    def _calls(self, stage: str, start: str) -> list[str]:
        self.assertEqual(self.stages[stage]["rc"], 0, self.stages[stage]["output"])
        return [call for call in self.stages[stage]["calls"] if call.startswith(start)]

    def test_a_second_deploy_changes_nothing(self) -> None:
        self.assertGreater(self.stages["on"]["changed"], 0)
        self.assertEqual(len(self._calls("again", "compose")), 1)
        self.assertEqual(self._calls("again", "pull"), [])
        self.assertEqual(self.stages["again"]["changed"], 0)

    def test_a_change_restarts_only_its_service_and_keeps_the_registration(
        self,
    ) -> None:
        [up] = self._calls("changed", "compose")
        self.assertIn(" up ", up)
        self.assertIn("state/.runner", self.files["changed"])
        before, after = self.project["services"], self.changed["services"]
        self.assertEqual(
            [name for name in before if before[name] != after[name]], [ENGINE, RUNNER]
        )

    def test_a_change_compose_cannot_see_restarts_the_service_it_belongs_to(
        self,
    ) -> None:
        def digests(project: dict) -> dict[str, str]:
            return {
                name: service["labels"]["infinito.actions.config-sha256"]
                for name, service in project["services"].items()
            }

        before = digests(self.project)
        for change, project, service in (
            ("registration token", self.renewed, RUNNER),
            ("public address", self.moved, EGRESS),
        ):
            with self.subTest(change=change):
                after = digests(project)
                self.assertEqual(
                    [name for name in before if before[name] != after[name]], [service]
                )

    def test_a_changed_engine_script_restarts_the_engine(self) -> None:
        self.assertEqual(
            self.project["services"][ENGINE]["labels"][
                "infinito.actions.config-sha256"
            ],
            hashlib.sha256(self.engine_script.rstrip().encode()).hexdigest(),
        )

    def test_a_removal_that_gitea_refuses_fails_and_can_run_again(self) -> None:
        self.assertNotEqual(self.stages["off while Gitea refuses"]["rc"], 0)
        self.assertIn("state/.runner", self.files["off while Gitea refuses"])

    def test_a_registration_cut_short_does_not_block_the_removal(self) -> None:
        self._calls("off after a broken write", "compose")
        self.assertEqual(self.files["off after a broken write"], [])

    def test_only_the_archive_of_the_current_job_image_stays(self) -> None:
        self.assertEqual(len(self._calls("changed", "pull")), 1)
        self.assertEqual(
            [name for name in self.files["changed"] if name.startswith("images/")],
            [
                self.changed["services"][ENGINE]["environment"][
                    "GITEA_ACTIONS_JOB_ARCHIVE"
                ].lstrip("/")
            ],
        )

    def test_an_engine_under_the_shared_kernel_fails_the_deploy(self) -> None:
        [up, down] = [
            call
            for call in self.stages["shared kernel"]["calls"]
            if call.startswith("compose")
        ]
        self.assertIn(" up ", up)
        self.assertTrue(down.endswith(" down "), down)
        self.assertNotEqual(self.stages["shared kernel"]["rc"], 0)

    def test_switching_off_removes_project_registration_and_files(self) -> None:
        [down] = self._calls("off", "compose")
        self.assertIn(" down --volumes", down)
        [deleted] = self._calls("off", "exec")
        self.assertRegex(deleted, r'-X "DELETE" .*/api/v1/admin/actions/runners/7"')
        self.assertEqual(self.files["off"], [])
        self.assertFalse(self.directory.exists())

    def test_a_deployment_without_the_runner_stays_untouched(self) -> None:
        self.assertEqual(self._calls("never on", "exec"), [])
        self.assertEqual(self.stages["never on"]["changed"], 0)

    def test_the_registration_token_is_in_one_file_only(self) -> None:
        self.assertNotIn(TOKEN, self.stages["on"]["output"])
        self.assertNotIn(TOKEN, "\n".join(self.stages["on"]["calls"]))
        self.assertNotIn(TOKEN, json.dumps([self.project, self.job]))
        self.assertEqual(stat.S_IMODE(self.token_mode) & 0o077, 0)

    def test_a_job_cannot_leave_the_project(self) -> None:
        self.assertEqual(self._findings(self.project), [])

    def test_a_job_gets_no_way_to_the_engine_and_has_an_end(self) -> None:
        self.assertEqual(_matching({"job": self.job}, JOB_FINDINGS), [])

    def test_negative_control_each_job_setting_is_found(self) -> None:
        open_job = {"runner": {"capacity": 2}, "container": {"privileged": True}}
        open_job["container"]["valid_volumes"] = ["**"]
        self.assertEqual(
            _matching({"job": open_job}, JOB_FINDINGS),
            [f"job {finding}" for finding in JOB_FINDINGS],
        )

    def test_every_label_runs_in_the_image_the_deploy_pulled(self) -> None:
        [pull] = self._calls("on", "pull")
        shipped = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_SERVICES)))
        self.assertEqual(
            [label.split(":docker://") for label in self.job["runner"]["labels"]],
            [
                [label, pull.split()[1]]
                for label in shipped["gitea"]["actions"]["labels"]
            ],
        )

    def test_negative_control_each_way_out_is_found(self) -> None:
        engine = self.project["services"][ENGINE]
        [secret, _state] = self._secrets()
        controls = {
            f"{ENGINE} mounts a path outside the project": {
                "volumes": [
                    *engine["volumes"],
                    "/var/run/docker.sock:/var/run/docker.sock",
                ]
            },
            f"{ENGINE} holds every capability": {"cap_add": ["ALL"]},
            f"{ENGINE} may fill the disk of the host": {"annotations": {DISK: "rw"}},
            f"{ENGINE} is privileged": {"privileged": True},
            f"{ENGINE} shares a namespace of the host": {"pid": "host"},
            f"{ENGINE} publishes a port": {"ports": ["2376:2376"]},
            f"{ENGINE} reads an env file of the platform": {"env_file": [".env"]},
            f"{ENGINE} leaves without the proxy": {
                "networks": {**engine["networks"], "gitea": {}}
            },
            f"{ENGINE} sees a secret of the runner": {
                "volumes": [*engine["volumes"], f"{secret}:/token:ro"]
            },
            f"{ENGINE} has no mem_limit": {"mem_limit": None, "memswap_limit": None},
            f"{ENGINE} runs under the shared kernel": {"runtime": "runc"},
            f"{ENGINE} may use swap beyond its memory": {"memswap_limit": None},
        }
        for finding, values in controls.items():
            with self.subTest(finding=finding):
                self.assertEqual(
                    self._findings(_change(self.project, ENGINE, **values)), [finding]
                )

    def test_the_proxy_refuses_every_network_of_the_platform(self) -> None:
        subnets = dict(iter_subnets())
        self.assertTrue(subnets)
        for owner, subnet in subnets.items():
            for address in (subnet[0], subnet[-1]):
                with self.subTest(owner=owner, address=address):
                    self.assertFalse(self.proxy.lets_through(str(address), 443))

    def test_the_proxy_refuses_every_public_address_of_the_node(self) -> None:
        for address in [*PUBLIC.values(), *INTERFACES["ipv4"], *INTERFACES["ipv6"]]:
            with self.subTest(address=address):
                self.assertFalse(self.proxy.lets_through(address, 443))

    def test_the_proxy_lets_a_job_reach_gitea_and_the_web_only(self) -> None:
        instance = urlsplit(
            self.project["services"][RUNNER]["environment"]["GITEA_INSTANCE_URL"]
        )
        for host, port, reachable in (
            (instance.hostname, instance.port, True),
            (instance.hostname, 22, False),
            ("192.0.2.80", 80, True),
            ("192.0.2.80", 443, True),
            ("192.0.2.80", 22, False),
            *((address, 80, False) for address in METADATA),
        ):
            with self.subTest(host=host, port=port):
                self.assertEqual(self.proxy.lets_through(host, port), reachable)

    def test_the_runner_network_belongs_to_no_other_role(self) -> None:
        [config] = self.project["networks"]["actions"]["ipam"]["config"]
        own = ipaddress.ip_network(config["subnet"])
        proxy = self.project["services"][EGRESS]["networks"]["actions"]["ipv4_address"]
        self.assertEqual(
            [owner for owner, subnet in iter_subnets() if subnet.overlaps(own)], []
        )
        self.assertIn(ipaddress.ip_address(proxy), own)
        self.assertNotIn(
            ipaddress.ip_address(proxy), ipaddress.ip_network(config["ip_range"])
        )

    def _secrets(self) -> list[Path]:
        return [self.directory / name for name in ("registration-token", "state")]

    def _findings(self, project: dict) -> list[str]:
        return isolation_findings(project, self.directory, self._secrets())


if __name__ == "__main__":
    unittest.main()
