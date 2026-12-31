# covers: utils/roles/db/kubernetes.py
from __future__ import annotations

import unittest
from typing import Any

from utils.roles.db.kubernetes import admin_call, write_host

ROLE = "svc-db-postgres"


def _applications(**engine: Any) -> dict[str, Any]:
    return {ROLE: {"services": {"postgres": engine}}}


class TestWriteHost(unittest.TestCase):
    def test_the_address_is_the_write_service_of_the_role(self) -> None:
        found = _applications(modes={"kubernetes": {"write_service": "entry"}})
        self.assertEqual(f"entry.{ROLE}.svc", write_host(found, ROLE, "postgres"))

    def test_a_role_without_one_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "write_service"):
            write_host(_applications(), ROLE, "postgres")


class TestAdminCall(unittest.TestCase):
    def test_the_call_leads_to_the_writer_and_carries_no_password(self) -> None:
        call = admin_call(_applications(cluster={"name": "main"}), ROLE, "postgres")
        self.assertEqual([f"main-rw.{ROLE}.svc", "psql"], call.split()[-2:])

    def test_a_role_without_a_cluster_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, r"cluster\.name"):
            admin_call(_applications(), ROLE, "postgres")

    def test_an_engine_without_a_client_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "no SQL client"):
            admin_call({}, "svc-db-redis", "redis")


if __name__ == "__main__":
    unittest.main()
