# covers: group_vars/all/18_api.yml utils/cache/api.py
from __future__ import annotations

import unittest

from jinja2.nativetypes import NativeEnvironment

from utils.cache.api import provider_enabled, resolve_api
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openpost"
VARIABLES = load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
KEYED = ("x", "meta", "threads", "linkedin", "youtube", "tiktok")
COMPLETE = {"client_id": "id", "client_secret": "secret"}


class Deploy:
    def __init__(self, inventory: dict) -> None:
        """
        Args:
            inventory: the API mapping of the inventory.
        """
        self.api = resolve_api({"API": inventory})
        self.environment = NativeEnvironment()
        self.environment.filters["bool"] = bool
        self.scope: dict = {
            "lookup": self.lookup,
            "application_id": "web-app-openpost",
            "OPENPOST_SIMULATOR_ENABLED": False,
        }
        for name in (
            "OPENPOST_KEYED_PROVIDERS",
            "OPENPOST_PROVIDER_CREDENTIALS",
            "OPENPOST_PROVIDERS_WITHOUT_KEYS",
        ):
            value = VARIABLES[name]
            self.scope[name] = self.render(value) if isinstance(value, str) else value

    def lookup(self, kind: str, key: str) -> object:
        if kind == "api_enabled":
            return provider_enabled(self.api, key)
        provider, credential = key.split(".")
        return self.api[provider][credential]

    def render(self, value: str) -> object:
        return self.environment.from_string(value).render(**self.scope)

    def messages(self) -> list[str]:
        tasks = [
            task
            for task in load_yaml_any(str(ROLE_DIR / "tasks/00_core.yml"))
            if "ansible.builtin.debug" in task
        ]
        return [
            str(self.render(task["ansible.builtin.debug"]["msg"]))
            for task in tasks
            if self.environment.compile_expression(task["when"])(**self.scope)
        ]


class TestNetworkKeys(unittest.TestCase):
    def test_without_any_key_every_network_is_off_and_named(self) -> None:
        deploy = Deploy({})
        self.assertEqual(deploy.scope["OPENPOST_PROVIDER_CREDENTIALS"], {})
        (message,) = deploy.messages()
        for network in KEYED:
            self.assertIn(network, message.split(": ")[-1].split(", "))

    def test_a_missing_key_switches_only_that_network_off(self) -> None:
        for missing in KEYED:
            with self.subTest(missing=missing):
                inventory = dict.fromkeys(KEYED, COMPLETE)
                inventory[missing] = {"client_id": "id", "client_secret": ""}
                deploy = Deploy(inventory)
                self.assertEqual(
                    set(deploy.scope["OPENPOST_PROVIDER_CREDENTIALS"]),
                    set(KEYED) - {missing},
                )
                (message,) = deploy.messages()
                self.assertEqual(message.split(": ")[-1], missing)

    def test_the_deploy_says_nothing_when_every_network_has_its_keys(self) -> None:
        deploy = Deploy(dict.fromkeys(KEYED, COMPLETE))
        self.assertEqual(deploy.messages(), [])
