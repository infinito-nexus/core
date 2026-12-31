# covers: ** reason: observe recorded it reading the repository as a whole
"""The swarm pre-create of a media network, run against mocked probes.

Evaluates the conditions and the argv of ``tasks/utils/network/create/media.yml``
the way Ansible does, for a network whose two parts are absent, half created,
present as required, or present with a drift.
"""

from __future__ import annotations

import json
import unittest
from typing import Any

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

from .test_network_relay_create import SWARM_HANDLERS, _conditions, _holds, _render

MEDIA_TASKS = (
    PROJECT_ROOT / "roles/sys-svc-compose/tasks/utils/network/create/media.yml"
)
SUBNET = "192.168.105.240/28"
MEDIA = {"name": "coturn-media", "subnet": SUBNET}
SETTINGS: dict[str, Any] = {
    "Name": "coturn-media-config",
    "ConfigOnly": True,
    "Scope": "local",
    "IPAM": {"Config": None},
    "Labels": {"nexus.infinito.subnet": SUBNET},
}
BRIDGE: dict[str, Any] = {
    "Name": "coturn-media",
    "Driver": "bridge",
    "Scope": "swarm",
    "ConfigOnly": False,
    "ConfigFrom": {"Network": "coturn-media-config"},
    "IPAM": {"Config": None},
}
CREATE_SETTINGS = [
    "container",
    "network",
    "create",
    "--config-only",
    "--subnet",
    SUBNET,
    "--label",
    f"nexus.infinito.subnet={SUBNET}",
    "coturn-media-config",
]
REFUSED_WITH = {
    "--config-from": {
        "--aux-address",
        "--gateway",
        "--ip-range",
        "--ipam-driver",
        "--ipam-opt",
        "--ipv4",
        "--ipv6",
        "--label",
        "--opt",
        "--subnet",
        "-o",
    },
    "--config-only": {"--attachable", "--ingress", "--internal", "--scope"},
}


def _refused(argv: list[str]) -> list[str]:
    """Return what makes Docker refuse a ``network create``.

    A network that takes its settings from another one may bring none of its
    own, and one that only holds settings may not say how it is operated
    (``validateConfiguration`` of libnetwork).

    Args:
        argv: the command.
    """
    flags = [arg.partition("=")[0] for arg in argv]
    return [
        flag
        for kind, refused in REFUSED_WITH.items()
        if kind in flags
        for flag in flags
        if flag in refused
    ]


def _tasks() -> list[dict]:
    """The tasks in run order, each block child carrying the ``when`` and the
    ``vars`` of its block."""
    flat: list[dict] = []
    for task in load_yaml_any(str(MEDIA_TASKS), default_if_missing=[]):
        flat.extend(
            {
                **child,
                "when": _conditions(task) + _conditions(child),
                "vars": {**task.get("vars", {}), **child.get("vars", {})},
            }
            for child in task.get("block", [])
        )
        if "block" not in task:
            flat.append(task)
    return flat


def _drift(task: dict, facts: dict) -> list[bool]:
    """Returns:
    Whether the assertions of ``task`` hold, for each item of its loop.
    """
    if not _holds(task, facts):
        return []
    return [
        all(
            _render("{{ (" + condition + ") | bool }}", {**facts, "item": item})
            for condition in task["ansible.builtin.assert"]["that"]
        )
        for item in _render(task["loop"], facts)
    ]


def _flow(*parts: dict, listed: tuple[str, ...] = (), **variables: Any) -> dict:
    """Walk the task file the way one play run does.

    Args:
      parts: the objects ``network inspect`` prints, one per existing part.
      listed: further names the substring filter of ``network ls`` returns.
      variables: play variables such as ``SYS_DOCKER_DAEMONM_MTU``.

    Returns:
      ``created``: the argv of every create that runs; ``sound``: whether every
      drift check that ran holds; ``refused``: what Docker refuses in them.
    """
    names = [*(part["Name"] for part in parts), *listed]
    facts: dict[str, Any] = {
        "media_net": MEDIA,
        **variables,
        "sys_svc_compose_media_ls": {
            "stdout_lines": [json.dumps({"Name": name}) for name in names]
        },
        "sys_svc_compose_media_inspect": {"stdout": json.dumps(list(parts))},
    }
    created: list[list[str]] = []
    sound = True
    for task in _tasks():
        own = {
            name: _render(value, facts) for name, value in task.get("vars", {}).items()
        }
        if "ansible.builtin.set_fact" in task and _holds(task, facts):
            facts.update(
                {
                    name: _render(value, facts)
                    for name, value in task["ansible.builtin.set_fact"].items()
                }
            )
        elif "ansible.builtin.assert" in task:
            sound = sound and all(_drift(task, {**facts, **own}))
        elif task["name"].startswith("✅ Create") and _holds(task, facts):
            argv = task["ansible.builtin.command"]["argv"]
            created.append(
                _render(argv, {**facts, **own})
                if isinstance(argv, str)
                else [_render(arg, facts) for arg in argv]
            )
    refused = [flag for argv in created for flag in _refused(argv)]
    return {"created": created, "sound": sound, "refused": refused}


class TestAnAbsentNetworkIsCreated(unittest.TestCase):
    def test_the_settings_come_first_and_the_bridge_takes_them(self) -> None:
        result = _flow()
        self.assertEqual(result["refused"], [])
        settings, bridge = result["created"]
        self.assertEqual(settings, CREATE_SETTINGS)
        self.assertEqual(
            bridge,
            [
                "container",
                "network",
                "create",
                "--driver",
                "bridge",
                "--scope",
                "swarm",
                "--config-from",
                "coturn-media-config",
                "coturn-media",
            ],
        )

    def test_the_configured_mtu_reaches_the_bridge(self) -> None:
        result = _flow(SYS_DOCKER_DAEMONM_MTU=1400)
        self.assertEqual(result["refused"], [])
        self.assertEqual(
            result["created"][0],
            [
                *CREATE_SETTINGS[:-1],
                "--opt",
                "com.docker.network.driver.mtu=1400",
                CREATE_SETTINGS[-1],
            ],
        )

    def test_an_unset_mtu_is_left_to_docker(self) -> None:
        self.assertEqual(_flow(SYS_DOCKER_DAEMONM_MTU=0)["created"][0], CREATE_SETTINGS)

    def test_names_that_only_contain_it_count_as_absent(self) -> None:
        result = _flow(listed=("x-coturn-media", "coturn-media-old"))
        self.assertEqual(len(result["created"]), 2)

    def test_a_run_that_stopped_halfway_is_finished(self) -> None:
        result = _flow(SETTINGS)
        self.assertTrue(result["sound"])
        self.assertEqual([argv[-1] for argv in result["created"]], ["coturn-media"])


class TestAPresentNetworkIsCheckedNotCreated(unittest.TestCase):
    def test_a_matching_network_is_kept(self) -> None:
        result = _flow(SETTINGS, BRIDGE)
        self.assertEqual((result["created"], result["sound"]), ([], True))

    def test_every_drift_fails(self) -> None:
        drifts = {
            "settings network is a real one": (
                {**SETTINGS, "ConfigOnly": False},
                BRIDGE,
            ),
            "subnet": (
                {**SETTINGS, "Labels": {"nexus.infinito.subnet": "10.0.9.0/24"}},
                BRIDGE,
            ),
            "no subnet": ({**SETTINGS, "Labels": {}}, BRIDGE),
            "driver": (SETTINGS, {**BRIDGE, "Driver": "overlay"}),
            "scope": (SETTINGS, {**BRIDGE, "Scope": "local"}),
            "other settings": (SETTINGS, {**BRIDGE, "ConfigFrom": {"Network": ""}}),
            "no settings": (SETTINGS, {**BRIDGE, "ConfigFrom": None}),
        }
        for name, parts in drifts.items():
            with self.subTest(drift=name):
                self.assertFalse(_flow(*parts)["sound"])


class TestTheHandlerRunsBeforeTheStackDeploys(unittest.TestCase):
    @staticmethod
    def _position(needle: str) -> int:
        handlers = load_yaml_any(str(SWARM_HANDLERS), default_if_missing=[])
        return next(
            index for index, task in enumerate(handlers) if needle in json.dumps(task)
        )

    def _loop(self) -> str:
        handlers = load_yaml_any(str(SWARM_HANDLERS), default_if_missing=[])
        return handlers[self._position("create/media.yml")]["loop"]

    def test_the_network_exists_before_the_deploy_references_it(self) -> None:
        self.assertLess(
            self._position("create/media.yml"), self._position("stack deploy")
        )

    def test_a_compose_flush_never_runs_the_lookup(self) -> None:
        self.assertEqual(_render(self._loop(), {"IS_SWARM_MODE": False}), [])

    def test_a_swarm_flush_runs_it(self) -> None:
        with self.assertRaisesRegex(Exception, "media_networks"):
            _render(self._loop(), {"IS_SWARM_MODE": True, "DEPLOYMENT_MODE": "swarm"})


if __name__ == "__main__":
    unittest.main()
