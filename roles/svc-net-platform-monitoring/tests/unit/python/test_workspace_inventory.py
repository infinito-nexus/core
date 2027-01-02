# covers: ansible.cfg cli/administration/inventory/validate/** group_vars/** plugins/filter/** plugins/lookup/** roles/*/meta/** roles/svc-net-platform-monitoring/vars/main.yml roles/sys-preflight/lookup_plugins/** utils/**
from __future__ import annotations

import contextlib
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from jinja2 import Environment, StrictUndefined, select_autoescape

from cli.administration.inventory.validate.settings import validate_settings
from plugins.filter.platform.monitoring import FilterModule
from utils.cache.yaml import dump_yaml_str, load_yaml
from utils.platform_monitoring import ROLE, VARIABLE, inventory_refusals
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLES_DIR = PROJECT_ROOT / "roles"
HOST = "shop"
PROMETHEUS = "web-app-prometheus"
DIGEST = "ab" * 32


def checked(host_vars, *groups):
    """Args:
    host_vars: the variables of the one host of a customer inventory.
    groups: the roles that inventory deploys on it.

    Returns:
        ``(refused, missing)``: what the inventory guard refuses and what the
        inventory check of a deploy names.
    """
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        children = {group: {"hosts": {HOST: {}}} for group in groups}
        (root / "servers.yml").write_text(
            dump_yaml_str({"all": {"children": children}}), encoding="utf-8"
        )
        (root / "host_vars").mkdir()
        (root / "host_vars" / f"{HOST}.yml").write_text(
            dump_yaml_str(host_vars), encoding="utf-8"
        )
        warnings = io.StringIO()
        with contextlib.redirect_stderr(warnings):
            missing = validate_settings(root, ROLES_DIR)
    return inventory_refusals(host_vars, HOST), missing + [
        line for line in warnings.getvalue().splitlines() if "could not" in line
    ]


class TestWorkspaceInventory(unittest.TestCase):
    def test_a_share_passes_the_guard_and_the_check_of_the_deploy(self):
        self.assertEqual(checked({VARIABLE: {"agent": False}}, ROLE), ([], []))

    def test_negative_control_a_credential_of_the_instance_is_named(self):
        _, missing = checked({VARIABLE: {"agent": False}}, ROLE, PROMETHEUS)
        self.assertEqual(len(missing), 1, missing)
        self.assertIn(f"{HOST}: {PROMETHEUS} lacks the credentials", missing[0])
        self.assertIn("metricz_bearer", missing[0])


class TestDigestLine(unittest.TestCase):
    def line(self, federated, workspace, digest):
        """Args:
        federated: whether the host shares a federated kind.
        workspace: the ``WORKSPACE`` of the deploy, empty outside one.
        digest: the digest the deploy read.

        Returns:
            The digest line the deploy writes, empty when it drops it.
        """
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        env.filters.update(FilterModule().filters())
        env.filters["bool"] = bool
        source = load_yaml(str(ROLES_DIR / ROLE / ROLE_FILE_VARS_MAIN))
        return env.from_string(source["PLATFORM_MONITORING_DIGEST_LINE"]).render(
            PLATFORM_MONITORING_FEDERATED=federated,
            PLATFORM_MONITORING_WORKSPACE=workspace,
            PLATFORM_MONITORING_DIGEST=digest,
            inventory_hostname=HOST,
        )

    def test_without_a_digest_outside_a_workspace_no_bearer_is_admitted(self):
        self.assertEqual(self.line(True, "", ""), "")

    def test_a_digest_admits_its_bearer_only_while_a_kind_is_shared(self):
        self.assertEqual(self.line(True, "", DIGEST), f"{HOST} {DIGEST}")
        self.assertEqual(self.line(False, "", DIGEST), "")

    def test_a_workspace_without_its_digest_fails_the_deploy(self):
        with self.assertRaisesRegex(Exception, "no lowercase SHA-256"):
            self.line(True, "11111111-1111-4111-8111-111111111111", "")


if __name__ == "__main__":
    unittest.main()
