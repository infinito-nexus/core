# covers: roles/svc-db-mariadb/tests/e2e/cli/** roles/svc-db-mariadb/files/sql/create/** roles/svc-db-mariadb/files/sql/drop/** roles/svc-db-mariadb/templates/test.env.j2 roles/svc-db-mariadb/templates/sql/consumer.sql.j2 roles/svc-db-mariadb/filter_plugins/mariadb_kubernetes.py roles/svc-db-mariadb/vars/main.yml roles/test-e2e-cli/files/shared/kubernetes/** utils/roles/db/mariadb.py utils/roles/db/sign_in.py
from __future__ import annotations

import base64
import unittest

from tests.integration.infrastructure.kubernetes._sign_in import KUBECTL, SignIn

NAME = "svc-db-mariadb-sign-in"


class TestSignIn(SignIn, unittest.TestCase):
    ROLE = "svc-db-mariadb"
    PROGRAMS = (
        KUBECTL,
        "svc-db-mariadb/tests/integration/python/files/fixtures/cluster/container",
    )
    ANSWER = f"{NAME}@%|1"
    OTHERS = (f"{NAME}@%|0", "root@localhost|1")

    def test_the_password_stands_in_no_argument_list(self) -> None:
        sql = base64.b64decode(self.given["SIGN_IN_CREATE_B64"]).decode()
        (password,) = [
            line.split("'")[1] for line in sql.splitlines() if "@db_pwd  :=" in line
        ]
        client = base64.b64decode(self.given["SIGN_IN_CLIENT_B64"]).decode()
        self.assertNotIn(password, client)
        self.assertIn(base64.b64encode(password.encode()).decode(), client)


if __name__ == "__main__":
    unittest.main()
