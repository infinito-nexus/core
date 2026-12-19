# covers: roles/web-app-semaphore/** tests/unit/*/roles/web-app-semaphore/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import copy
import functools
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.variants import get_variants
from utils.roles.applications.variant.services import SEMAPHORE_SERVICE_KEY
from utils.roles.applications.variants import (
    _resolve_round_include,
    services_overrides_for_round,
)

ROLES_DIR = Path(PROJECT_ROOT) / "roles"
SEMAPHORE = "web-app-semaphore"
KNOT = "svc-dns-knot"


@functools.cache
def all_variants():
    return get_variants(roles_dir=str(ROLES_DIR), readonly=True)


@functools.cache
def _round(primary: str, index: int) -> tuple[dict, tuple[str, ...]]:
    return round_of(primary, index)


def semaphore_primaries() -> list[str]:
    """Returns:
    Every role a round of which can deploy Semaphore: Semaphore itself and
    each role whose variants declare the primary-only Semaphore edge.
    """
    return sorted(
        role
        for role, variants in all_variants().items()
        if role == SEMAPHORE
        or any(
            SEMAPHORE_SERVICE_KEY in ((variant or {}).get("services") or {})
            for variant in variants or []
        )
    )


def knot_findings(services: dict, include: tuple[str, ...]) -> list[str]:
    """Args:
        services: the resolved services map of web-app-semaphore in a round.
        include: the roles the round deploys.

    Returns:
        One message when the round runs workspace operations under the knot
        DNS flavor without deploying svc-dns-knot, whose workspace step alone
        sets the workspace_dns fact every apply requires.
    """
    semaphore = services.get("semaphore") or {}
    if "deploy" not in semaphore or "workspaces" not in semaphore:
        return []
    if semaphore["workspaces"]["dns"]["flavor"] != "knot":
        return []
    if KNOT in include:
        return []
    return [f"the round runs workspaces under the knot flavor without {KNOT}"]


def round_of(primary: str, index: int) -> tuple[dict, tuple[str, ...]]:
    overrides = services_overrides_for_round(
        roles_dir=str(ROLES_DIR),
        round_index=index,
        primary_app_variants={primary: index},
    )
    include = _resolve_round_include(
        primary_apps=[primary], services_overrides=overrides
    )
    return overrides, include


class TestWorkspaceDnsTopology(unittest.TestCase):
    def test_every_round_with_semaphore_deploys_the_dns_server_its_workspaces_need(
        self,
    ):
        primaries = semaphore_primaries()
        self.assertGreater(len(primaries), 1)
        knot_rounds = 0
        for primary in primaries:
            for index in range(len(all_variants()[primary])):
                with self.subTest(primary=primary, variant=index):
                    overrides, include = _round(primary, index)
                    if SEMAPHORE not in include:
                        continue
                    self.assertEqual(knot_findings(overrides[SEMAPHORE], include), [])
                    knot_rounds += KNOT in include
        self.assertGreater(knot_rounds, 0)

    def test_negative_control_a_knot_round_without_the_server_is_found(self):
        overrides, _ = _round(SEMAPHORE, 0)
        dropped = copy.deepcopy(overrides)
        dropped[SEMAPHORE]["knot"] = {"enabled": False, "shared": False}
        include = _resolve_round_include(
            primary_apps=[SEMAPHORE], services_overrides=dropped
        )
        self.assertNotIn(KNOT, include)
        self.assertEqual(len(knot_findings(dropped[SEMAPHORE], include)), 1)


if __name__ == "__main__":
    unittest.main()
