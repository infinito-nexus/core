# covers: roles/web-app-atmo/** roles/web-app-atmo/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
"""The mirror of atmo's events goes on in Node-RED: with its own account, with the old state, and never in silence."""

from __future__ import annotations

import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.filter.core import to_bool
from ansible.plugins.loader import filter_loader
from ansible.template import Templar, trust_as_template
from jinja2 import Environment, StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from cli.administration.inventory.provision.users_generator import (
    required_user_policies,
)
from plugins.lookup.config import LookupModule as ConfigLookup
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
ROLE = ROLES / "web-app-atmo"
TASKS = ROLE / "tasks"
BRIDGE_ACCOUNT = "atmo-bridge"
PLATFORM_ADMIN = "platform_administrator"
PARTNERS = (
    "web-app-atmo",
    "web-app-bluesky",
    "web-app-mobilizon",
    "web-app-nodered",
)


def _facts(relative: str) -> dict:
    """
    Args:
        relative: a task file below ``tasks/`` that sets its facts in one task.
    """
    (facts,) = (
        task["ansible.builtin.set_fact"]
        for task in load_yaml_any(TASKS / relative)
        if "ansible.builtin.set_fact" in task
    )
    return facts


def _evaluate(expression: str, lookups: dict, **variables: object) -> object:
    """
    Args:
        expression: a Jinja expression without its braces.
        lookups: the answers of the lookups, by the name and the terms joined by a blank.
        variables: the variables it is evaluated with.
    """
    environment = Environment(undefined=StrictUndefined)  # noqa: S701 - compiles expressions of task files, renders no markup
    environment.globals["lookup"] = lambda *terms: lookups[" ".join(terms)]
    environment.filters["bool"] = to_bool
    return environment.compile_expression(expression)(**variables)


def _user(key: str) -> dict:
    return {"email": f"{key}@example.org", "password": f"secret-of-{key}"}


def _signs_in_with(account_expression: str) -> dict:
    """
    Args:
        account_expression: the value of ``ATMO_BRIDGE_ACCOUNT``.

    Returns:
        The address and the password the engine gets.
    """
    lookups = {f"users {key}": _user(key) for key in (BRIDGE_ACCOUNT, PLATFORM_ADMIN)}
    account = _evaluate(account_expression.strip()[2:-2], lookups)
    settings = _facts("sync/atmo/mobilizon.yml")["atmo_mirror_settings"]
    return {
        key: _evaluate(settings[key].strip()[2:-2], {}, ATMO_BRIDGE_ACCOUNT=account)
        for key in ("email", "password")
    }


class TestMirrorIdentity(unittest.TestCase):
    def setUp(self) -> None:
        self.account = load_yaml(ROLE / ROLE_FILE_VARS_MAIN)["ATMO_BRIDGE_ACCOUNT"]

    def test_the_mirror_signs_in_as_its_own_account(self) -> None:
        self.assertEqual(_signs_in_with(self.account), _user(BRIDGE_ACCOUNT))

    def test_the_inventory_pins_the_account_its_own_password(self) -> None:
        for application_ids in (["web-app-atmo"], ["web-app-mobilizon"]):
            with self.subTest(application_ids=application_ids):
                self.assertIn(
                    BRIDGE_ACCOUNT, required_user_policies(ROLES, application_ids)
                )
        self.assertNotIn(
            BRIDGE_ACCOUNT, required_user_policies(ROLES, ["web-app-matomo"])
        )


class TestBridgeMemory(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        filter_loader.add_directory(str(ROLE / "filter_plugins"))

    def _memory(self, *states: dict | None) -> object:
        """
        Args:
            states: what each host printed.
        """
        templar = Templar(
            loader=DataLoader(),
            variables={
                "atmo_bridge_states": {
                    "results": [{"stdout": json.dumps(state)} for state in states]
                }
            },
        )
        expression = _facts("utils/bridge_memory.yml")["atmo_bridge_memory"]
        return templar.template(trust_as_template(expression))

    def test_no_event_an_older_host_knows_is_forgotten(self) -> None:
        shared, before, after = (
            {"kind": "event", "left": f"at://did:plc:dora/event/{key}", "right": key}
            for key in "123"
        )
        older = {"at": 1000.5, "pairs": [shared, before]}
        newer = {"at": 2000.5, "pairs": [shared, after]}
        self.assertEqual(
            self._memory(newer, None, older),
            {"at": 2000.5, "pairs": [shared, after, before]},
        )

    def test_without_a_former_bridge_there_is_no_memory(self) -> None:
        self.assertEqual(self._memory(None, None), {})


class TestGuard(unittest.TestCase):
    def setUp(self) -> None:
        self.conditions = [
            condition
            for task in load_yaml_any(TASKS / "utils" / "stack" / "guard.yml")
            for condition in task["ansible.builtin.assert"]["that"]
        ]

    def _passes(self, services: dict) -> list[bool]:
        """
        Args:
            services: what the inventory sets below ``services`` of atmo.

        Returns:
            Whether each condition of the guard holds, with the lookup the deploy uses.
        """
        variables = {
            "application_id": "web-app-atmo",
            "applications": {"web-app-atmo": {"services": services}},
            "group_names": list(PARTNERS),
            "IS_STACK_HOST": True,
        }
        templar = Templar(loader=DataLoader(), variables=variables)
        environment = NativeEnvironment(undefined=StrictUndefined)
        environment.globals["lookup"] = lambda _name, *terms: ConfigLookup(
            templar=templar
        ).run(terms, variables)[0]
        environment.filters["bool"] = to_bool
        return [
            environment.compile_expression(condition)(**variables)
            for condition in self.conditions
        ]

    def test_an_inventory_that_keeps_events_off_mobilizon_is_not_overruled(
        self,
    ) -> None:
        off = {"bridge": {"enabled": False}}
        mirror_off = {"nodered": {"syncs": {"atmo-mobilizon": {"enabled": False}}}}
        for name, services, passes in (
            ("nothing is set", {}, True),
            ("the former bridge is on", {"bridge": {"enabled": True}}, True),
            ("another value of the former bridge", {"bridge": {"cpus": "1"}}, True),
            ("the former bridge is off", off, False),
            ("both are off", off | mirror_off, True),
        ):
            with self.subTest(name):
                self.assertIs(all(self._passes(services)), passes)

    def test_a_mirror_that_would_end_in_silence_stops_the_deploy(self) -> None:
        condition, *_ = self.conditions
        switch = "config web-app-atmo services.nodered.syncs.atmo-mobilizon.enabled"
        for groups, enabled, stack_host, passes in (
            (["web-app-atmo", "web-app-nodered"], True, True, True),
            (["web-app-atmo"], False, True, True),
            (["web-app-atmo"], True, True, False),
            (["web-app-atmo"], True, False, True),
        ):
            with self.subTest(groups=groups, enabled=enabled, stack_host=stack_host):
                result = _evaluate(
                    condition,
                    {switch: enabled},
                    application_id="web-app-atmo",
                    group_names=groups,
                    IS_STACK_HOST=stack_host,
                )
                self.assertIs(result, passes)


if __name__ == "__main__":
    unittest.main()
