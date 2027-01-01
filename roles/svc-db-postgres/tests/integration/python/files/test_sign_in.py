# covers: roles/svc-db-postgres/tests/e2e/cli/** roles/svc-db-postgres/templates/test.env.j2 roles/svc-db-postgres/filter_plugins/postgres_kubernetes.py roles/svc-db-postgres/vars/main.yml roles/test-e2e-cli/files/shared/kubernetes/** utils/roles/db/cloudnativepg/** utils/roles/db/sign_in.py
from __future__ import annotations

import base64
import json
import unittest

from tests.integration.infrastructure.kubernetes._sign_in import KUBECTL, SignIn


class TestSignIn(SignIn, unittest.TestCase):
    ROLE = "svc-db-postgres"
    PROGRAMS = (KUBECTL,)
    ANSWER = "svc-db-postgres-sign-in|f"
    OTHERS = ("svc-db-postgres-sign-in|t", "postgres|f")

    def test_the_password_stands_in_secrets_only(self) -> None:
        items = [
            item
            for name in ("SIGN_IN_LOGIN_B64", "SIGN_IN_CLIENT_B64")
            for item in json.loads(base64.b64decode(self.given[name]))["items"]
        ]
        secrets = [item for item in items if item["kind"] == "Secret"]
        (password,) = {
            base64.b64decode(item["data"]["password"]).decode() for item in secrets
        }
        self.assertEqual(2, len(secrets))
        others = json.dumps([item for item in items if item not in secrets])
        self.assertNotIn(password, others)


if __name__ == "__main__":
    unittest.main()
