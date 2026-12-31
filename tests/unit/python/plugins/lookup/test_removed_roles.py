# covers: roles/web-app-mattermost/meta/services.yml
from __future__ import annotations

import unittest

from ansible.errors import AnsibleError

from plugins.lookup.removed_roles import LookupModule

ROLE = "web-app-minio"
APP = "web-app-mattermost"


class RemovedRolesLookupTests(unittest.TestCase):
    def message(self, group_names: list[str], applications: dict) -> str:
        (message,) = LookupModule().run(
            [], variables={"group_names": group_names, "applications": applications}
        )
        return message

    def test_a_host_in_the_group_of_the_role_gets_the_message(self) -> None:
        self.assertIn(f"group {ROLE}", self.message([APP, ROLE], {}))

    def test_an_application_bound_to_the_role_gets_the_message(self) -> None:
        self.assertIn(
            f"applications.{APP}.services.minio",
            self.message([APP], {APP: {"services": {"minio": {"enabled": True}}}}),
        )

    def test_a_host_without_the_role_gets_no_message(self) -> None:
        self.assertEqual(
            self.message([APP], {APP: {"services": {"seaweedfs": {"enabled": True}}}}),
            "",
        )

    def test_missing_groups_fail(self) -> None:
        with self.assertRaises(AnsibleError):
            LookupModule().run([], variables={"applications": {}})

    def test_arguments_fail(self) -> None:
        for terms, options in (([ROLE], {}), ([], {"role": ROLE})):
            with (
                self.subTest(terms=terms, options=options),
                self.assertRaises(AnsibleError),
            ):
                LookupModule().run(terms, variables={"group_names": []}, **options)


if __name__ == "__main__":
    unittest.main()
