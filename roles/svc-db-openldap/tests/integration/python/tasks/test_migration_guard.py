"""A standalone slapd moves to the HA form only after its live configuration was read and fits."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "standalone_container.sh"
GUARD = {
    "ansible.builtin.include_role": {
        "name": "svc-db-openldap",
        "tasks_from": "ha/02_migration_guard.yml",
    }
}
FITTING = "dn: cn=config\n\ndn: cn={0}core,cn=schema,cn=config\n"
EXTRA = {
    "IAM_ACCOUNT_MAX_LENGTH": 64,
    "LDAP": {
        "DN": {"ROOT": "dc=example,dc=org"},
        "USER": load_yaml_any(str(PROJECT_ROOT / "group_vars/all/12_ldap.yml"))["LDAP"][
            "USER"
        ],
    },
    "MASK_CREDENTIALS_IN_LOGS": False,
    "OPENLDAP_BIND_DN": "cn=administrator,dc=example,dc=org",
    "OPENLDAP_CONTAINER_ADDRESS": "openldap",
    "OPENLDAP_DIRECTORY_EDITOR_GROUP_DNS": ["cn=editors,dc=example,dc=org"],
    "OPENLDAP_HA_HOST_IDS": ["mgr-01", "mgr-02", "mgr-03"],
    "OPENLDAP_HA_PEER_TEMPLATE": "openldap-{host}:389",
    "STACK_HOST": "localhost",
    "_ldap_user_id": "uid",
    "ansible_become": False,
}


def _guard(live: str | None) -> dict[str, Any]:
    """Run the guard.

    Args:
        live: cn=config the standalone server answers; None when it does not answer.
    """
    with tempfile.TemporaryDirectory() as tmp:
        if live is not None:
            (Path(tmp) / "live.ldif").write_text(live, encoding="utf-8")
        return play_with_fake_container(Path(tmp), FIXTURE, [GUARD], EXTRA)


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestMigrationGuard(unittest.TestCase):
    def test_a_server_that_does_not_answer_stops_the_migration(self) -> None:
        run = _guard(None)
        self.assertNotEqual(0, run["rc"], run["output"])

    def test_a_schema_the_cluster_would_lose_stops_the_migration(self) -> None:
        run = _guard(f"{FITTING}\ndn: cn={{9}}payroll,cn=schema,cn=config\n")
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("payroll", run["output"])

    def test_binds_that_write_stop_the_migration(self) -> None:
        run = _guard(f"{FITTING}olcLastBind: TRUE\n")
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn("bypass olcReadOnly", run["output"])

    def test_a_configuration_that_fits_lets_the_migration_go_on(self) -> None:
        run = _guard(FITTING)
        self.assertEqual(0, run["rc"], run["output"])


if __name__ == "__main__":
    unittest.main()
