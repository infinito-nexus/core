# covers: roles/** group_vars/** plugins/** utils/**
from __future__ import annotations

import importlib
import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES

gates = importlib.import_module(
    "roles.svc-ai-models.tests.unit.python.test_engine_gates"
)

SWITCH = "ORT_DISABLE_TELEMETRY"
HERMES = "web-app-hermes"
BROKER = "svc-ai-agent-broker"
ENGINE = "svc-ai-libretranslate-engine"
ROLES = {
    ENGINE: {},
    "svc-ai-s1": {"S1_FLAVOR": "onnx"},
    HERMES: {},
}
OPENCLAW = {"env": {"HOME": "/home/node"}}


def _render(role: str, source: str, variables: dict, telemetry: object) -> str:
    """
    Args:
        role: a role whose image carries a reporting onnxruntime.
        source: the text of one of its templates.
        variables: the values the template reads beside the role's own ID.
        telemetry: the value of its ``services.<entity>.telemetry``.
    """
    key = f"services.{entity_name(role)}.telemetry"

    def lookup(name: str, *terms, **_kwargs) -> object:
        return telemetry if (name, terms) == ("config", (role, key)) else ""

    return gates.render(source, {"application_id": role, **variables}, lookup)


def _switch(role: str, telemetry: object) -> str | None:
    """
    Args:
        role: a role whose image carries a reporting onnxruntime.
        telemetry: the value of its ``services.<entity>.telemetry``.

    Returns:
        What the rendered env file hands to onnxruntime.
    """
    rendered = _render(role, gates.sources(role)["env"], ROLES[role], telemetry)
    entries = dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)
    return entries.get(SWITCH)


def _build_switch(telemetry: object) -> str | None:
    """
    Args:
        telemetry: the value of the engine's ``telemetry`` key.

    Returns:
        What the image build hands to onnxruntime: a build argument reaches a
        step only when the Dockerfile declares it ahead of that step.
    """
    texts = gates.sources(ENGINE)
    service = entity_name(ENGINE)
    rendered = _render(
        ENGINE, texts["compose"], {"LIBRETRANSLATE_ENGINE_SERVICE": service}, telemetry
    )
    stage = texts["dockerfile"].rpartition("\nFROM ")[2]
    ahead = stage.rpartition("\nRUN ")[0].splitlines()
    declared = {line.split()[1] for line in ahead if line.startswith("ARG ")}
    args = load_yaml_str(rendered)[service]["args"]
    return args[SWITCH] if SWITCH in declared else None


def _shipped(role: str) -> object:
    services = load_yaml(str(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES))
    return services[entity_name(role)]["telemetry"]


def _broker_platforms(platforms: dict, hermes: dict) -> dict:
    """
    Args:
        platforms: the agent platforms the broker offers.
        hermes: the inventory's overrides of the Hermes entity.

    Returns:
        The platforms the rendered env file hands to the broker.
    """
    lines = [
        line
        for line in gates.sources(BROKER)["env"].splitlines()
        if "_hermes_env" in line or line.startswith("AGENT_PLATFORMS=")
    ]
    rendered = Templar(
        loader=DataLoader(),
        variables={
            "AGENT_BROKER_PLATFORMS": platforms,
            "DEPLOYMENT_MODE": "swarm",
            "applications": {HERMES: {"services": {"hermes": hermes}}},
            "group_names": [BROKER, HERMES],
            "playbook_dir": str(PROJECT_ROOT),
        },
    ).template(trust_as_template("\n".join(lines)))
    return json.loads(rendered.strip().split("=", 1)[1])


class TestOnnxruntimeTelemetry(unittest.TestCase):
    def test_the_shipped_config_switches_the_reports_off(self) -> None:
        for role in ROLES:
            with self.subTest(role=role):
                self.assertEqual(_switch(role, _shipped(role)), "1")

    def test_an_inventory_override_reaches_the_library(self) -> None:
        for role in ROLES:
            for telemetry, expected in ((True, "0"), ("true", "0"), ("false", "1")):
                with self.subTest(role=role, telemetry=telemetry):
                    self.assertEqual(_switch(role, telemetry), expected)

    def test_the_engine_build_gets_the_same_switch_as_its_container(self) -> None:
        for telemetry in (_shipped(ENGINE), True, "true", "false"):
            with self.subTest(telemetry=telemetry):
                self.assertEqual(_build_switch(telemetry), _switch(ENGINE, telemetry))


class TestPersonalHermesAgents(unittest.TestCase):
    def test_an_agent_gets_the_switch_beside_its_own_environment(self) -> None:
        env = {"API_SERVER_ENABLED": "true"}
        offered = {"hermes": {"port": 8642, "env": env}, "openclaw": OPENCLAW}
        for hermes, expected in (
            ({}, 1),
            ({"telemetry": True}, 0),
            ({"telemetry": "false"}, 1),
        ):
            with self.subTest(hermes=hermes):
                self.assertEqual(
                    _broker_platforms(offered, hermes),
                    {
                        "hermes": {"port": 8642, "env": {**env, SWITCH: expected}},
                        "openclaw": OPENCLAW,
                    },
                )

    def test_a_refused_hermes_platform_stays_absent(self) -> None:
        offered = {"openclaw": OPENCLAW}
        self.assertEqual(_broker_platforms(offered, {}), offered)


if __name__ == "__main__":
    unittest.main()
