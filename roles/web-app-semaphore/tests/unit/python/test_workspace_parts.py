# covers: roles/web-app-semaphore/meta/services.yml roles/web-app-semaphore/meta/tests.yml roles/web-app-semaphore/meta/variants.yml roles/web-app-semaphore/tests/e2e/playwright/test-provision.js roles/web-app-semaphore/tests/e2e/playwright/test-workspace-runners.js roles/web-app-keycloak/tests/e2e/playwright/test-organizations.js
from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_TESTS,
    ROLE_FILE_META_VARIANTS,
)

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
SPECS = "tests/e2e/playwright"
KEYCLOAK_SPECS = PROJECT_ROOT / "roles" / "web-app-keycloak" / SPECS
PART_CALL = re.compile(r'(requireWorkspaces\()(?:"([^"]+)")?\)')
GROUP_CALL = re.compile(r'(workspaceGroup\("[^"]+", )"([^"]*)"')
SOURCES = {
    "provision": (ROLE / SPECS / "test-provision.js", PART_CALL),
    "workspace-runners": (ROLE / SPECS / "test-workspace-runners.js", PART_CALL),
    "partners-keycloak": (KEYCLOAK_SPECS / "test-organizations.js", GROUP_CALL),
}


def required_suites(suite: str, text: str) -> set[str]:
    """Args:
        suite: a key of ``SOURCES``.
        text: the text of its spec, possibly planted.

    Returns:
        The suite of every gate in the text, ``<suite>`` or ``<suite>-<part>``.
    """
    _, call = SOURCES[suite]
    return {f"{suite}-{part}" if part else suite for _, part in call.findall(text)}


def declared_suites(suite: str) -> set[str]:
    services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
    return {
        name
        for name in services["semaphore"]["workspaces"]["suites"]
        if re.fullmatch(rf"{suite}(-\d+)?", name)
    }


def shared_partner_variants(workers: list[int]) -> list[int]:
    """Args:
        workers: ``playwright.parallel``, the roles each variant tests at once.

    Returns:
        Every variant that lists a partner suite and tests roles side by side.
    """
    variants = load_yaml_any(str(ROLE / ROLE_FILE_META_VARIANTS))
    return [
        index
        for index, variant in enumerate(variants)
        if workers[index] != 1
        and any(
            suite.startswith("partners-")
            for suite in variant["services"]
            .get("semaphore", {})
            .get("workspaces", {})
            .get("suites", [])
        )
    ]


class TestWorkspaceParts(unittest.TestCase):
    def test_a_variant_with_a_partner_suite_tests_one_role_at_a_time(self) -> None:
        tests = load_yaml_any(str(ROLE / ROLE_FILE_META_TESTS))
        self.assertEqual(shared_partner_variants(tests["playwright"]["parallel"]), [])

    def test_negative_control_partner_variants_side_by_side_are_reported(self) -> None:
        count = len(load_yaml_any(str(ROLE / ROLE_FILE_META_VARIANTS)))
        self.assertNotEqual(shared_partner_variants([2] * count), [])

    def test_every_part_a_spec_requires_is_declared_and_the_reverse(self) -> None:
        for suite, (path, _) in SOURCES.items():
            with self.subTest(suite=suite):
                self.assertEqual(
                    required_suites(suite, read_text(str(path))),
                    declared_suites(suite),
                )

    def test_negative_control_a_gate_on_an_undeclared_part_is_reported(self) -> None:
        for suite, (path, call) in SOURCES.items():
            with self.subTest(suite=suite):
                text = read_text(str(path))
                gate = next(found for found in call.finditer(text) if found[2])
                planted = text.replace(
                    gate[0], gate[0].replace(f'"{gate[2]}"', '"99"'), 1
                )
                self.assertEqual(
                    required_suites(suite, planted) - declared_suites(suite),
                    {f"{suite}-99"},
                )


if __name__ == "__main__":
    unittest.main()
