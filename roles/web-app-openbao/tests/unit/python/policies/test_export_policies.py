# covers: roles/web-app-openbao/** roles/web-app-openbao/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-keycloak/vars/main.yml roles/web-app-semaphore/vars/main.yml
from __future__ import annotations

import unittest

from .._policy_support import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    EXPORT_ACCESSOR,
    JWT_ACCESSOR,
    effective,
    parse,
    planted,
    render,
)


class TestTheExportPolicies(unittest.TestCase):
    def test_the_export_policy_is_templated_on_the_role(self) -> None:
        role = f"{{{{identity.entity.aliases.{EXPORT_ACCESSOR}.metadata.role}}}}"
        self.assertEqual(
            parse(render("tenant-export")),
            {
                f"tenant/data/{role}/*": {"read"},
                f"tenant/metadata/{role}/*": {"list"},
            },
        )

    def test_the_export_policy_names_the_export_accessor_not_the_task_one(
        self,
    ) -> None:
        rendered = render("tenant-export")
        self.assertNotIn(JWT_ACCESSOR, rendered)

    def test_the_shared_export_policy_reads_the_export_platform_entries(
        self,
    ) -> None:
        self.assertEqual(
            parse(render("export-shared")),
            {
                "platform/data/export/*": {"read"},
                "platform/metadata/export/owners/": {"list"},
            },
        )

    def test_the_scheduled_export_tasks_list_and_read_the_owners_and_read_s3(
        self,
    ) -> None:
        grants = parse(render("export-shared"))
        self.assertEqual(
            effective(grants, "platform/metadata/export/owners/"), {"list"}
        )
        for path in ("platform/data/export/owners/ws-0a", "platform/data/export/s3"):
            with self.subTest(path=path):
                self.assertEqual(effective(grants, path), {"read"})
        for path in (
            "platform/metadata/export/owners/ws-0a",
            "platform/metadata/export/",
            "tenant/data/ws-0a/x",
            "platform/data/store/semaphore",
        ):
            with self.subTest(path=path):
                self.assertEqual(effective(grants, path), set())

    def test_control_a_shared_export_policy_that_lists_all_export_metadata_fails(
        self,
    ) -> None:
        grants = planted(
            "export-shared",
            'path "platform/metadata/export/*" {\n  capabilities = ["list"]\n}',
        )
        self.assertNotEqual(
            grants,
            {
                "platform/data/export/*": {"read"},
                "platform/metadata/export/owners/": {"list"},
            },
        )
        self.assertEqual(effective(grants, "platform/metadata/export/"), {"list"})


if __name__ == "__main__":
    unittest.main()
