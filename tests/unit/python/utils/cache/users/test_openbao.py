# covers: group_vars/all/05_paths.yml utils/cache/users/openbao.py
from __future__ import annotations

import unittest

from utils.cache.users.openbao import user_references
from utils.openbao_client import OpenBaoError

REFERENCES = {
    field: {"openbao": f"platform/fixture/ws-1/users/alice#{field}"}
    for field in ("password", "email", "firstname", "lastname")
}


class TestUserReferences(unittest.TestCase):
    def test_the_password_and_the_personal_fields_may_hold_a_reference(self) -> None:
        found = user_references({"alice": {**REFERENCES, "nickname": "a"}})
        self.assertEqual(
            {".".join(parts): str(ref) for parts, ref in found},
            {
                f"users.alice.{field}": reference["openbao"]
                for field, reference in REFERENCES.items()
            },
        )

    def test_negative_control_the_user_name_may_not_hold_a_reference(self) -> None:
        for field in ("username", "nickname", "tokens"):
            with self.subTest(field=field), self.assertRaises(OpenBaoError) as caught:
                user_references({"alice": {field: REFERENCES["password"]}})
            self.assertIn(f"users.alice.{field}:", str(caught.exception))

    def test_negative_control_a_whole_user_as_reference_is_refused(self) -> None:
        with self.assertRaises(OpenBaoError) as caught:
            user_references({"alice": REFERENCES["password"]})
        self.assertIn("users.alice:", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
