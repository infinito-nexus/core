from __future__ import annotations

import copy
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VARIANTS

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
ALWAYS_ON = "tor"
GUIDE = "docs"
MONITORING = "checkmk"
MONITORING_SUITE = "workspace-monitoring"
LDAP_ROUND = frozenset({"ldap", "lam"})
FIXED_ROUNDS = 3


def _yaml(relative: str):
    return load_yaml_str(read_text(str(ROLE / relative)))


def integration_flags(base: dict, variants: list) -> set[str]:
    """The service flags a variant switches, without the role's own entities.

    Args:
        base: the role's ``meta/services.yml``.
        variants: the entries of its ``meta/variants.yml``.

    Returns:
        Keys whose ``enabled`` follows ``group_names`` in ``base``, plus keys
        only a variant declares.
    """
    dynamic = {
        key
        for key, entry in base.items()
        if isinstance(entry, dict) and "group_names" in str(entry.get("enabled", ""))
    }
    declared = {key for variant in variants for key in variant.get("services", {})}
    return (dynamic | (declared - set(base))) - {ALWAYS_ON}


def enabled_flags(variant: dict, flags: set[str]) -> set[str]:
    """The flags a variant sets to a literal ``true``.

    Args:
        variant: one entry of ``meta/variants.yml``.
        flags: the flags to inspect.
    """
    services = variant.get("services", {})
    return {key for key in flags if (services.get(key) or {}).get("enabled") is True}


def runs_monitoring(variant: dict) -> bool:
    """Args:
        variant: one entry of ``meta/variants.yml``.

    Returns:
        Whether the variant lists the suite that needs Checkmk.
    """
    semaphore = variant.get("services", {}).get("semaphore") or {}
    return MONITORING_SUITE in semaphore.get("workspaces", {}).get("suites", [])


def matrix_findings(base: dict, variants: list) -> list[str]:
    """Args:
        base: the role's ``meta/services.yml``.
        variants: the entries of its ``meta/variants.yml``.

    Returns:
        One message per deviation, empty when the matrix holds.
    """
    if len(variants) <= FIXED_ROUNDS:
        return [
            f"expected a suite-split round after V{FIXED_ROUNDS}, found {len(variants)} variants"
        ]
    flags = integration_flags(base, variants)
    full = flags - {GUIDE, MONITORING}
    expected = (
        full,
        {GUIDE},
        set(LDAP_ROUND),
        *(
            full | {MONITORING} if runs_monitoring(variant) else full
            for variant in variants[FIXED_ROUNDS:]
        ),
    )
    findings = []
    for index, (variant, want) in enumerate(zip(variants, expected, strict=True)):
        got = enabled_flags(variant, flags)
        if got != want:
            findings.append(
                f"V{index + 1} enables {sorted(got)}, expected {sorted(want)}"
            )
        tor = (variant.get("services", {}).get(ALWAYS_ON) or {}).get("enabled")
        if tor is not True:
            findings.append(f"V{index + 1} does not keep {ALWAYS_ON} on")
    return findings


class TestVariantMatrix(unittest.TestCase):
    def setUp(self):
        self.base = _yaml(ROLE_FILE_META_SERVICES)
        self.variants = _yaml(ROLE_FILE_META_VARIANTS)

    def test_the_shipped_matrix_holds(self):
        self.assertEqual(matrix_findings(self.base, self.variants), [])

    def test_a_further_round_with_docs_alone_is_reported(self):
        variants = [*self.variants, copy.deepcopy(self.variants[1])]
        self.assertEqual(
            [
                finding.split(" ", 1)[0]
                for finding in matrix_findings(self.base, variants)
            ],
            [f"V{len(variants)}"],
        )

    def test_a_matrix_without_a_suite_split_round_is_reported(self):
        self.assertEqual(
            matrix_findings(self.base, self.variants[:FIXED_ROUNDS]),
            [
                f"expected a suite-split round after V{FIXED_ROUNDS}, found {FIXED_ROUNDS} variants"
            ],
        )

    def test_an_integration_missing_from_the_suite_split_round_is_reported(self):
        variants = copy.deepcopy(self.variants)
        variants[4]["services"]["gitea"]["enabled"] = False
        self.assertEqual(len(matrix_findings(self.base, variants)), 1)

    def test_an_integration_missing_from_the_split_full_round_is_reported(self):
        variants = copy.deepcopy(self.variants)
        variants[3]["services"]["lam"]["enabled"] = False
        self.assertEqual(len(matrix_findings(self.base, variants)), 1)

    def test_checkmk_follows_the_monitoring_suite_alone(self):
        (home,) = [
            index
            for index, variant in enumerate(self.variants)
            if runs_monitoring(variant)
        ]
        for index, enabled in ((home, False), (FIXED_ROUNDS, True), (0, True)):
            with self.subTest(round=index, checkmk=enabled):
                variants = copy.deepcopy(self.variants)
                variants[index]["services"][MONITORING] = {"enabled": enabled}
                self.assertEqual(
                    [
                        finding.split(" ", 1)[0]
                        for finding in matrix_findings(self.base, variants)
                    ],
                    [f"V{index + 1}"],
                )

    def test_sso_in_the_ldap_round_is_reported(self):
        variants = copy.deepcopy(self.variants)
        variants[2]["services"]["sso"]["enabled"] = True
        self.assertEqual(len(matrix_findings(self.base, variants)), 1)

    def test_an_integration_switched_on_beside_docs_is_reported(self):
        variants = copy.deepcopy(self.variants)
        variants[1]["services"]["gitea"]["enabled"] = True
        self.assertEqual(len(matrix_findings(self.base, variants)), 1)

    def test_an_integration_missing_from_the_full_round_is_reported(self):
        variants = copy.deepcopy(self.variants)
        variants[0]["services"]["ldap"]["enabled"] = False
        self.assertEqual(len(matrix_findings(self.base, variants)), 1)

    def test_the_onion_switched_off_is_reported(self):
        variants = copy.deepcopy(self.variants)
        variants[2]["services"][ALWAYS_ON]["enabled"] = False
        self.assertEqual(
            matrix_findings(self.base, variants), ["V3 does not keep tor on"]
        )


if __name__ == "__main__":
    unittest.main()
