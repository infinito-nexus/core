# covers: cli/administration/inventory/migrations/__init__.py cli/administration/inventory/migrations/optional_system_services.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.administration.inventory.migrations import (
    MIGRATIONS,
    MIGRATIONS_RECORD,
    Migration,
    ordered,
    run_migrations,
)
from cli.administration.inventory.ruamel_io import dump_document, load_document
from cli.administration.inventory.validate.variables import read_variables
from cli.administration.inventory.migrations.optional_system_services import roles
from plugins.filter.invokable_paths import get_invokable_paths
from utils.roles.validation.invokable import _is_role_invokable

HOST = "server"
INVENTORY = "all:\n  children:\n    web-app-gitea:\n      hosts:\n        server:\n"
HOST_VARS = (
    "applications:\n"
    "  web-app-gitea:\n"
    "    services:\n"
    "      hlth_container:\n"
    "        enabled: false\n"
    "users:\n"
    "  administrator:\n"
    "    password: !vault |\n"
    "      $ANSIBLE_VAULT;1.1;AES256\n"
    "      36613066303561353835\n"
)


class TestOptionalSystemServicesMigration(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.inventory = Path(tmp.name) / "inventory.yml"
        self.host_vars = Path(tmp.name) / "host_vars" / f"{HOST}.yml"
        self.inventory.write_text(INVENTORY, encoding="utf-8")
        self.host_vars.parent.mkdir()
        self.host_vars.write_text(HOST_VARS, encoding="utf-8")

    def _run(self) -> list[str]:
        return run_migrations(self.inventory, self.host_vars, HOST, MIGRATIONS)

    def _groups_with_host(self) -> set[str]:
        children = load_document(self.inventory)["all"]["children"]
        return {
            name
            for name, group in children.items()
            if HOST in ((group or {}).get("hosts") or {})
        }

    def _drop_host_from(self, role: str) -> None:
        document = load_document(self.inventory)
        document["all"]["children"][role]["hosts"].pop(HOST)
        dump_document(self.inventory, document)

    def _texts(self) -> tuple[str, str]:
        files = (self.inventory, self.host_vars)
        return tuple(f.read_text() for f in files)  # nocheck: cache-read -- tempfiles

    def test_an_inventory_without_the_groups_gains_every_one(self) -> None:
        self.assertEqual(["optional-system-services"], self._run())
        self.assertEqual(set(roles()) | {"web-app-gitea"}, self._groups_with_host())

    def test_a_second_run_changes_nothing(self) -> None:
        self._run()
        before = self._texts()
        self.assertEqual([], self._run())
        self.assertEqual(before, self._texts())

    def test_a_membership_the_operator_removed_stays_removed(self) -> None:
        self._run()
        self._drop_host_from("svc-ctl-hlth-runtime")
        self._run()
        self.assertNotIn("svc-ctl-hlth-runtime", self._groups_with_host())

    def test_without_the_record_the_removed_membership_comes_back(self) -> None:
        self._run()
        self._drop_host_from("svc-ctl-hlth-runtime")
        document = load_document(self.host_vars)
        del document[MIGRATIONS_RECORD]
        dump_document(self.host_vars, document)
        self._run()
        self.assertIn("svc-ctl-hlth-runtime", self._groups_with_host())

    def test_the_inventory_set_flag_and_the_vault_survive(self) -> None:
        self._run()
        host_vars = load_document(self.host_vars)
        flag = host_vars["applications"]["web-app-gitea"]["services"]["hlth_container"]
        self.assertIs(False, flag["enabled"])
        self.assertIn("$ANSIBLE_VAULT", self._texts()[1])
        self.assertEqual(
            {"optional-system-services": "17.1.0"}, dict(host_vars[MIGRATIONS_RECORD])
        )

    def test_the_validator_reads_the_record(self) -> None:
        self.assertIn(MIGRATIONS_RECORD, read_variables())

    def test_every_group_the_migration_adds_is_an_invokable_role(self) -> None:
        invokable = get_invokable_paths()
        added = roles()
        self.assertTrue(added)
        self.assertEqual(
            [], [role for role in added if not _is_role_invokable(role, invokable)]
        )


class TestMigrationOrder(unittest.TestCase):
    def _migration(self, name: str, since: str) -> Migration:
        return Migration(id=name, since=since, apply=lambda inventory, host: False)

    def test_migrations_run_by_release_not_by_text(self) -> None:
        later = self._migration("later", "17.10.0")
        earlier = self._migration("earlier", "17.9.0")
        self.assertEqual(
            ["earlier", "later"], [m.id for m in ordered((later, earlier))]
        )

    def test_a_duplicate_id_is_refused(self) -> None:
        twice = (self._migration("same", "17.1.0"), self._migration("same", "17.2.0"))
        with self.assertRaises(SystemExit):
            ordered(twice)


if __name__ == "__main__":
    unittest.main()
