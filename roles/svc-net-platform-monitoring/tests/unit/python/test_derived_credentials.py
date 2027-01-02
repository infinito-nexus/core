from __future__ import annotations

import ast
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.platform.monitoring import FilterModule
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE_VARS = PROJECT_ROOT / "roles/svc-net-platform-monitoring" / ROLE_FILE_VARS_MAIN
WORKSPACE = "0a1b2c3d-0000-4000-8000-00000000abcd"


def _literal(rendered):
    """Args:
    rendered: one rendered role variable.

    Returns:
        The value Ansible turns it into: a reference mapping stays a mapping.
    """
    try:
        return ast.literal_eval(rendered)
    except (ValueError, SyntaxError):
        return rendered


class DerivedCredentialTests(unittest.TestCase):
    def render(self, name, workspace, credentials):
        """Args:
        name: the role variable to render.
        workspace: the task's ``WORKSPACE``, empty outside a workspace task.
        credentials: what ``lookup('config')`` holds for the role's
            ``secrets.credentials``.

        Returns:
            ``(value, read)``: the rendered variable and every reference the
            stand-in OpenBao session read.
        """
        role_vars = load_yaml(str(ROLE_VARS))
        read = []
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        env.filters.update(FilterModule().filters())

        def resolve(reference, credential):
            read.append(reference["openbao"])
            return f"from {reference['openbao']}"

        def lookup(kind, *terms):
            if kind == "env":
                return workspace
            return credentials[terms[1].rsplit(".", 1)[1]]

        env.filters["platform_monitoring_resolve"] = resolve
        env.globals["lookup"] = lookup
        context = {
            "application_id": role_vars["application_id"],
            "inventory_hostname": "h",
        }
        references = (
            ("PLATFORM_MONITORING_DIGEST_REFERENCE", "CHECKMK_AGENT_KEY_REFERENCE")
            if workspace
            else ()
        )
        for key in ("PLATFORM_MONITORING_WORKSPACE", *references, name):
            rendered = env.from_string(str(role_vars[key])).render(**context)
            context[key] = rendered if key == name else _literal(rendered)
        return context[name].strip(), read

    def test_a_workspace_deploy_reads_core_derived_references_only(self):
        planted = {
            "federation_token_sha256": "chosen by the inventory",
            "agent_public_key": "chosen by the inventory",
        }
        digest, read = self.render("PLATFORM_MONITORING_DIGEST", WORKSPACE, planted)
        self.assertEqual(
            read, [f"monitoring/ws-{WORKSPACE}/federation/h#federation_token_sha256"]
        )
        self.assertNotIn("chosen by the inventory", digest)
        key, read = self.render("CHECKMK_AGENT_PUBLIC_KEY", WORKSPACE, planted)
        self.assertEqual(read, [f"monitoring/ws-{WORKSPACE}/agent/h#public_key"])
        self.assertNotIn("chosen by the inventory", key)

    def test_negative_control_outside_a_workspace_the_inventory_value_is_used(self):
        digest, read = self.render(
            "PLATFORM_MONITORING_DIGEST", "", {"federation_token_sha256": "ci"}
        )
        self.assertEqual((digest, read), ("ci", []))


if __name__ == "__main__":
    unittest.main()
