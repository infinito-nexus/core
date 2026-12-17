from __future__ import annotations

import unittest

from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-discourse"
TASKS = ROLE / "tasks" / "addons" / "discourse-chat-integration.yml"
STACK_HOST = ROLE / "tasks" / "04_stack_host.yml"
VARS = ROLE / ROLE_FILE_VARS_MAIN
APPLICATION_ID = "web-app-discourse"

PLUGIN = "chat_integration_enabled"
MATRIX = "chat_integration_matrix_enabled"
MATTERMOST = "chat_integration_mattermost_enabled"


def _config_lookup(values: dict[str, object]):
    """Build a ``lookup('config', application_id, <key>)`` stub.

    Args:
        values: the value each config key resolves to

    Returns:
        a callable standing in for Ansible's ``lookup``
    """

    def lookup(kind: str, application_id: str, key: str) -> object:
        assert (kind, application_id) == ("config", APPLICATION_ID)
        return values[key]

    return lookup


def _settings(matrix: bool, mattermost: bool) -> list[str]:
    """Render ``DISCOURSE_CHAT_INTEGRATION_SETTINGS`` for one round.

    Args:
        matrix: value of ``services.matrix.enabled``
        mattermost: value of ``services.mattermost.enabled``

    Returns:
        the site settings the addon task switches on
    """
    lookup = _config_lookup(
        {
            "services.matrix.enabled": matrix,
            "services.mattermost.enabled": mattermost,
        }
    )
    environment = NativeEnvironment(undefined=StrictUndefined)
    environment.filters["bool"] = bool
    expression = load_yaml_any(str(VARS))["DISCOURSE_CHAT_INTEGRATION_SETTINGS"]
    return environment.from_string(expression).render(
        lookup=lookup, application_id=APPLICATION_ID
    )


class TestChatIntegrationTask(unittest.TestCase):
    def test_a_matrix_round_switches_on_the_plugin_and_the_matrix_provider(
        self,
    ) -> None:
        self.assertEqual(_settings(matrix=True, mattermost=False), [PLUGIN, MATRIX])

    def test_a_mattermost_round_switches_on_the_mattermost_provider(self) -> None:
        self.assertEqual(_settings(matrix=False, mattermost=True), [PLUGIN, MATTERMOST])

    def test_a_round_with_both_partners_switches_on_both_providers(self) -> None:
        self.assertEqual(
            _settings(matrix=True, mattermost=True), [PLUGIN, MATRIX, MATTERMOST]
        )


class TestChatIntegrationWiring(unittest.TestCase):
    def test_the_stack_host_play_includes_the_addon_behind_its_gate(self) -> None:
        includes = [
            task
            for task in load_yaml_any(str(STACK_HOST))
            if task.get("include_tasks") == "addons/discourse-chat-integration.yml"
        ]

        self.assertEqual(len(includes), 1, includes)
        self.assertEqual(
            includes[0]["when"], "DISCOURSE_CHAT_INTEGRATION_ENABLED | bool"
        )

    def test_the_gate_follows_the_addon_enable_state(self) -> None:
        gate = load_yaml_any(str(VARS))["DISCOURSE_CHAT_INTEGRATION_ENABLED"]
        environment = NativeEnvironment(undefined=StrictUndefined)
        environment.filters["bool"] = lambda value: str(value).lower() == "true"

        for enabled in ("True", "False"):
            with self.subTest(enabled=enabled):
                lookup = _config_lookup(
                    {"addons.discourse-chat-integration.enabled": enabled}
                )
                self.assertIs(
                    environment.from_string(gate).render(
                        lookup=lookup, application_id=APPLICATION_ID
                    ),
                    enabled == "True",
                )


if __name__ == "__main__":
    unittest.main()
