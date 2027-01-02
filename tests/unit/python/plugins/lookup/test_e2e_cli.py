# covers: ansible.cfg meta/categories.yml plugins/__init__.py plugins/lookup/__init__.py plugins/lookup/e2e_cli.py roles/test-e2e-cli/**
from __future__ import annotations

import importlib
import unittest
from collections.abc import Mapping
from unittest.mock import MagicMock, patch

from ansible.errors import AnsibleError

from utils.roles.e2e_cli import E2E_CLI_ROLE
from utils.roles.entity.name import entity_name

e2e_cli_lookup = importlib.import_module("plugins.lookup.e2e_cli")

APPLICATIONS = {
    E2E_CLI_ROLE: {
        "services": {
            entity_name(E2E_CLI_ROLE): {"required_by": {"runtimes": ["dev", "act"]}}
        }
    },
    "web-app-other": "not a mapping",
}


def run(variables: dict, templar: object = None) -> dict:
    """
    Args:
        variables: the play variables.
        templar: the lookup's templar, ``None`` for none.

    Returns:
        The lookup's single result over ``APPLICATIONS``.
    """
    applications = MagicMock()
    applications.run.return_value = [APPLICATIONS]
    lookup = e2e_cli_lookup.LookupModule()
    lookup._templar = templar
    with patch.object(e2e_cli_lookup.lookup_loader, "get", return_value=applications):
        return lookup.run([], variables=variables)[0]


class _OnlyTheCliRole(dict):
    def __iter__(self):
        raise AssertionError("e2e_cli walked every application")

    items = values = keys = __iter__


class TestE2eCliLookup(unittest.TestCase):
    def test_only_the_cli_role_is_read_from_the_lazy_payload(self):
        applications = MagicMock()
        applications.run.return_value = [_OnlyTheCliRole(APPLICATIONS)]
        with patch.object(
            e2e_cli_lookup.lookup_loader, "get", return_value=applications
        ):
            result = e2e_cli_lookup.LookupModule().run([], variables={"RUNTIME": "dev"})
        self.assertTrue(result[0]["runs"])
        applications.run.assert_called_once_with(
            [], variables={"RUNTIME": "dev"}, lazy=True
        )

    def test_a_key_error_of_the_render_is_no_missing_role(self):
        class _FailingRender(Mapping):
            def __contains__(self, key):
                return key in APPLICATIONS

            def __getitem__(self, key):
                raise KeyError("a variable of the render")

            def __iter__(self):
                return iter(APPLICATIONS)

            def __len__(self):
                return len(APPLICATIONS)

        applications = MagicMock()
        applications.run.return_value = [_FailingRender()]
        with (
            patch.object(
                e2e_cli_lookup.lookup_loader, "get", return_value=applications
            ),
            self.assertRaisesRegex(KeyError, "of the render"),
        ):
            e2e_cli_lookup.LookupModule().run([], variables={"RUNTIME": "dev"})

    def test_a_payload_without_the_cli_role_runs_nothing(self):
        applications = MagicMock()
        applications.run.return_value = [{"web-app-other": {}}]
        with patch.object(
            e2e_cli_lookup.lookup_loader, "get", return_value=applications
        ):
            result = e2e_cli_lookup.LookupModule().run([], variables={"RUNTIME": "dev"})
        self.assertFalse(result[0]["runs"])

    def test_terms_are_refused(self):
        with self.assertRaises(AnsibleError):
            e2e_cli_lookup.LookupModule().run(["x"], variables={})

    def test_runs_follows_the_runtime(self):
        self.assertEqual({"role": E2E_CLI_ROLE, "runs": True}, run({"RUNTIME": "dev"}))
        self.assertFalse(run({"RUNTIME": "host"})["runs"])

    def test_templated_runtime_is_rendered_first(self):
        templar = MagicMock()
        templar.template.return_value = "act"
        self.assertTrue(run({"RUNTIME": "{{ runtime }}"}, templar)["runs"])
        templar.template.assert_called_once_with("{{ runtime }}")


if __name__ == "__main__":
    unittest.main()
