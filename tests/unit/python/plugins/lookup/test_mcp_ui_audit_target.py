from __future__ import annotations

import importlib
import unittest
from unittest.mock import MagicMock, patch

from ansible.errors import AnsibleError

lookup_module = importlib.import_module("plugins.lookup.mcp_ui_audit_target")

APPLICATIONS = {
    "web-app-openwebui": {"services": {"sso": {"enabled": True}}},
    "web-app-other": "not a mapping",
}


def run(variables, config_values):
    """
    Args:
        variables: the play variables.
        config_values: ``(application_id, path) -> value`` the config lookup
            answers; every other pair answers its default.

    Returns:
        ``(result, ui_audit_target call)`` of one lookup run.
    """
    applications = MagicMock()
    applications.run.return_value = [APPLICATIONS]
    config = MagicMock()
    config.run.side_effect = lambda terms, variables: [
        config_values.get((terms[0], terms[1]), terms[2])
    ]
    plugins = {"applications": applications, "config": config}
    lookup = lookup_module.LookupModule()
    lookup._templar = None
    with (
        patch.object(
            lookup_module.lookup_loader,
            "get",
            side_effect=lambda name, **_kwargs: plugins[name],
        ),
        patch.object(
            lookup_module, "adapter_providers", return_value={"b": {}, "a": {}}
        ),
        patch.object(
            lookup_module, "ui_audit_target", return_value={"provider": "a"}
        ) as target,
    ):
        result = lookup.run([], variables=variables)[0]
    return result, target.call_args


class TestMcpUiAuditTargetLookup(unittest.TestCase):
    def test_terms_are_refused(self):
        with self.assertRaises(AnsibleError):
            lookup_module.LookupModule().run(["x"], variables={})

    def test_the_round_and_the_providers_reach_the_target(self):
        result, call = run({"group_names": ["a", "web-app-openwebui"]}, {})
        group_names, providers, services, _flag = call.args
        self.assertEqual({"provider": "a"}, result)
        self.assertEqual(["a", "web-app-openwebui"], group_names)
        self.assertEqual(["a", "b"], providers)
        self.assertEqual({"web-app-openwebui": {"sso": {"enabled": True}}}, services)

    def test_the_flag_reads_rendered_config_values(self):
        _result, call = run(
            {"group_names": []},
            {("a", "on"): True, ("a", "text"): "True", ("a", "no"): "false"},
        )
        flag = call.args[3]
        self.assertTrue(flag("a", "on"))
        self.assertTrue(flag("a", "text"))
        self.assertFalse(flag("a", "no"))
        self.assertFalse(flag("a", "absent"))


if __name__ == "__main__":
    unittest.main()
