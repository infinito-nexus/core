# covers: meta/categories.yml utils/roles/applications/wazuh/log_sources.py utils/roles/applications/wazuh/monitoring.py
from __future__ import annotations

import unittest

from utils.roles.applications.wazuh.log_sources import (
    LOGGING_TEMPLATE,
    uncollected_errors,
    unwritten_unit_errors,
)
from utils.roles.applications.wazuh.monitoring import WATCHER, read_roles
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import FULL, MadeUpRoles

INCLUDE = "{{% include '{}' %}}\n"
BASE_TEMPLATE = "roles/sys-svc-container/templates/base.yml.j2"


class TestUnwrittenUnit(MadeUpRoles, unittest.TestCase):
    def errors(self, log: object, handed: str) -> list[str]:
        """
        Args:
            log: the source the contract names.
            handed: the unit the role hands to the platform.
        """
        name = "svc-bkp-demo"
        self.role(name, {**FULL, "log": log}, entry={"flavor": "a"})
        self.write(
            f"roles/{name}/{ROLE_FILE_VARS_MAIN}",
            f'application_id: {name}\nsystem_service_id: "{handed}"\n',
        )
        return unwritten_unit_errors(self.roles_dir, read_roles(self.roles_dir))

    def test_the_unit_a_role_writes_passes(self) -> None:
        for handed in ("svc-bkp-demo", "{{ application_id }}"):
            with self.subTest(handed=handed):
                self.assertEqual([], self.errors("unit:svc-bkp-demo", handed))

    def test_a_unit_nobody_writes_is_named(self) -> None:
        for log in ("unit:svc-bkp-dmeo", {"a": "unit:b.service", "c": "unit:d"}):
            with self.subTest(log=log):
                (error,) = self.errors(log, "{{ application_id }}")
                self.assertTrue(error.startswith("svc-bkp-demo: "), error)

    def test_a_unit_of_a_package_and_another_source_pass(self) -> None:
        for log in ("unit:docker.service", "proxy"):
            with self.subTest(log=log):
                self.assertEqual([], self.errors(log, ""))


class TestUncollected(MadeUpRoles, unittest.TestCase):
    def errors(self) -> list[str]:
        return uncollected_errors(self.roles_dir, read_roles(self.roles_dir))

    def test_an_app_with_a_container_passes(self) -> None:
        include = INCLUDE.format(LOGGING_TEMPLATE)
        self.role("web-app-open", compose=include)
        self.role("web-app-full", FULL, compose=include)
        self.assertEqual([], self.errors())

    def test_an_app_that_names_the_template_without_a_stack_is_named(self) -> None:
        files = {
            "web-app-template": "templates/service.yml.j2",
            "web-app-task": "tasks/01_core.yml",
            "web-app-filter": "filter_plugins/compose.py",
        }
        for name, file in files.items():
            self.role(name)
            self.write(f"roles/{name}/{file}", f"src: {LOGGING_TEMPLATE}\n")
        self.assertEqual(
            sorted(files), [error.split(": ")[0] for error in self.errors()]
        )

    def test_a_relative_path_to_the_template_counts(self) -> None:
        self.role("web-app-demo")
        self.write(
            "roles/web-app-demo/templates/service.yml.j2",
            INCLUDE.format(f"../../{LOGGING_TEMPLATE.removeprefix('roles/')}"),
        )
        self.assertEqual(1, len(self.errors()))

    def test_only_wazuh_itself_may_turn_its_log_off(self) -> None:
        for name in ("web-app-demo", WATCHER):
            self.role(
                name,
                {**FULL, "log": "none", "reasons": {"log": "no lines"}},
                compose=INCLUDE.format(LOGGING_TEMPLATE),
            )
        errors = self.errors()
        self.assertEqual(1, len(errors), errors)
        self.assertTrue(errors[0].startswith("web-app-demo: "), errors)

    def test_a_template_reached_through_another_one_counts(self) -> None:
        self.write(BASE_TEMPLATE, INCLUDE.format(LOGGING_TEMPLATE))
        self.role("web-app-demo")
        self.write(
            "roles/web-app-demo/templates/service.yml.j2",
            INCLUDE.format(BASE_TEMPLATE),
        )
        self.assertEqual(1, len(self.errors()))

    def test_templates_that_include_each_other_end_the_search(self) -> None:
        other = "roles/sys-svc-container/templates/other.yml.j2"
        self.write(BASE_TEMPLATE, INCLUDE.format(other))
        self.write(other, INCLUDE.format(BASE_TEMPLATE))
        self.role("web-app-demo")
        self.write(
            "roles/web-app-demo/templates/service.yml.j2",
            INCLUDE.format(BASE_TEMPLATE),
        )
        self.assertEqual([], self.errors())

    def test_a_test_of_the_role_may_name_the_template(self) -> None:
        self.role("web-app-demo")
        self.write(
            "roles/web-app-demo/tests/unit/python/test_demo.py",
            f'TEMPLATE = "{LOGGING_TEMPLATE}"\n',
        )
        self.assertEqual([], self.errors())


if __name__ == "__main__":
    unittest.main()
