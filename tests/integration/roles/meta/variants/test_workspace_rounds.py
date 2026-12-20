from __future__ import annotations

import copy
import functools
import ipaddress
import unittest
from collections.abc import Mapping, Sequence

from cli.meta.ci import query
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.variants import (
    _resolve_round_include,
    services_overrides_for_round,
)
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VARIANTS

from . import PROJECT_ROOT

ROLES_DIR = str(PROJECT_ROOT / "roles")
SEMAPHORE = "web-app-semaphore"
INCUS = "svc-virt-incus"
PROXMOX = "web-app-proxmox"
PROVISION = "provision"
PARTNERS = (
    SEMAPHORE,
    "web-app-openbao",
    "web-app-keycloak",
    "web-app-gitea",
    "web-svc-seaweedfs",
)
SMALLEST_TARGET_PREFIX = 30
PROVIDER_ROUNDS = ((INCUS, 0), (PROXMOX, 0))


@functools.cache
def _overrides(primary: str, index: int) -> dict[str, dict]:
    return services_overrides_for_round(
        roles_dir=ROLES_DIR,
        round_index=index,
        primary_app_variants={primary: index},
    )


@functools.cache
def _semaphore_rows() -> tuple[dict, ...]:
    return tuple(query.discover_rows(whitelist=SEMAPHORE))


def _semaphore_rounds() -> dict[int, tuple[str, ...]]:
    count = len(
        load_yaml_any(PROJECT_ROOT / "roles" / SEMAPHORE / ROLE_FILE_META_VARIANTS)
    )
    return {
        index: active_suites(_overrides(SEMAPHORE, index)) for index in range(count)
    }


def _workspace_rounds() -> list[tuple[str, int]]:
    """Returns:
    Every Semaphore round that runs a workspace suite, then the Incus round,
    whose Semaphore applies workspaces against Incus.
    """
    semaphore = [
        (SEMAPHORE, index) for index, suites in _semaphore_rounds().items() if suites
    ]
    return [*semaphore, (INCUS, 0)]


def _declared_suites() -> list[str]:
    services = load_yaml_any(
        PROJECT_ROOT / "roles" / SEMAPHORE / ROLE_FILE_META_SERVICES
    )
    return list(_path(services, "semaphore", "workspaces", "suites") or [])


def _path(services: Mapping, *keys: str) -> object:
    node: object = services
    for key in keys:
        if not isinstance(node, Mapping) or key not in node:
            return None
        node = node[key]
    return node


def _wide_ipv4(networks: object) -> bool:
    for network in networks if isinstance(networks, list) else []:
        try:
            parsed = ipaddress.ip_network(str(network), strict=False)
        except ValueError:
            continue
        if parsed.version == 4 and parsed.prefixlen <= SMALLEST_TARGET_PREFIX:
            return True
    return False


def active_suites(overrides: Mapping[str, Mapping]) -> tuple[str, ...]:
    """Args:
        overrides: a round's merged services map per role.

    Returns:
        The workspace suites Semaphore runs in the round: its
        ``workspaces.suites`` once ``deploy`` and ``workspaces`` are both set,
        as ``SEMAPHORE_WORKSPACES_ENABLED`` demands, else none.
    """
    entry = _path(overrides.get(SEMAPHORE) or {}, "semaphore") or {}
    if not isinstance(entry, Mapping) or "deploy" not in entry:
        return ()
    return tuple(_path(entry, "workspaces", "suites") or ())


def suite_findings(
    declared: Sequence[str], suites_per_round: Mapping[int, Sequence[str]]
) -> list[str]:
    """Args:
        declared: every suite ``meta/services.yml`` names.
        suites_per_round: Semaphore's round index -> the suites it runs there.

    Returns:
        One message per suite that no Semaphore round or more than one runs.
    """
    findings = []
    for suite in declared:
        rounds = [
            index for index, suites in suites_per_round.items() if suite in suites
        ]
        if len(rounds) != 1:
            findings.append(f"{suite} runs in Semaphore rounds {rounds}, not in one")
    return findings


def provider_findings(
    overrides_per_round: Mapping[tuple[str, int], Mapping[str, Mapping]],
) -> list[str]:
    """Args:
        overrides_per_round: (primary, round index) -> the merged services map
            per role of that provider round.

    Returns:
        One message per provider round that deploys no Semaphore or whose
        Semaphore skips the provision suite, so its incus or proxmox lifecycle
        specs run nowhere, and per provider round whose Semaphore runs another
        suite beside it, which then runs outside the Semaphore row that owns it.
    """
    findings = []
    for (primary, index), overrides in overrides_per_round.items():
        include = _resolve_round_include(
            primary_apps=[primary], services_overrides=dict(overrides)
        )
        suites = active_suites(overrides)
        if SEMAPHORE not in include:
            findings.append(f"{primary}#{index}: the round deploys no {SEMAPHORE}")
        elif PROVISION not in suites:
            findings.append(
                f"{primary}#{index}: Semaphore runs {list(suites)}, without {PROVISION}"
            )
        elif list(suites) != [PROVISION]:
            findings.append(
                f"{primary}#{index}: Semaphore runs {list(suites)}, more than {PROVISION}"
            )
    return findings


def own_job_findings(rows: Sequence[Mapping], role: str, count: int) -> list[str]:
    """Args:
        rows: the CI discovery rows, as ``cli.meta.ci.query.discover_rows``
            returns them.
        role: the role whose variants must each get a job.
        count: how many variants the role declares.

    Returns:
        One message per variant of *role* that has not exactly one row.
    """
    findings = []
    for index in range(count):
        matching = [
            row
            for row in rows
            if row.get("name") == role and row.get("variant") == index
        ]
        if len(matching) != 1:
            findings.append(f"{role}#{index}: {len(matching)} discovery rows")
    return findings


def round_findings(primary: str, overrides: Mapping[str, Mapping]) -> list[str]:
    """Args:
        primary: the primary app of the round.
        overrides: the round's merged services map per role.

    Returns:
        One message per partner or switch a workspace apply needs and the
        round lacks, empty when the round can run the workspace specs.
    """
    include = set(
        _resolve_round_include(primary_apps=[primary], services_overrides=overrides)
    )
    findings = [
        f"{primary}: the round deploys no {role}"
        for role in PARTNERS
        if role not in include
    ]
    semaphore = overrides.get(SEMAPHORE) or {}
    entry = _path(semaphore, "semaphore") or {}
    if "deploy" not in entry or "workspaces" not in entry:
        findings.append(f"{primary}: {SEMAPHORE} runs without deploy and workspaces")
    if _path(semaphore, "gitea", "enabled") is not True:
        findings.append(
            f"{primary}: {SEMAPHORE} runs without Gitea, so the deploy fixture "
            f"lists no platform host in workspaces.yml"
        )
    if not _wide_ipv4(_path(entry, "workspaces", "private_targets")):
        findings.append(
            f"{primary}: services.semaphore.workspaces.private_targets names no "
            f"IPv4 network of /{SMALLEST_TARGET_PREFIX} or wider"
        )
    if not _path(entry, "workspaces", "invite_client_id"):
        findings.append(
            f"{primary}: services.semaphore.workspaces.invite_client_id names no "
            f"store client, so the store specs of test-organizations.js skip"
        )
    keycloak = overrides.get("web-app-keycloak") or {}
    if _path(keycloak, "keycloak", "organizations", "enabled") is not True:
        findings.append(f"{primary}: Keycloak organizations are off")
    gitea = overrides.get("web-app-gitea") or {}
    if _path(gitea, "gitea", "workspaces", "enabled") is not True:
        findings.append(f"{primary}: the Gitea workspace organization is off")
    if primary == INCUS:
        incus = _path(overrides.get(INCUS) or {}, "incus") or {}
        if _path(incus, "api", "enabled") is not True:
            findings.append(f"{primary}: the Incus API is off")
        if not _path(incus, "api", "allowed_sources"):
            findings.append(f"{primary}: the Incus API admits no source")
        if _path(incus, "workspaces", "enabled") is not True:
            findings.append(f"{primary}: Incus workspaces are off")
    return findings


def _switched(
    overrides: Mapping[str, Mapping], role: str, keys: tuple[str, ...], value: object
) -> dict[str, dict]:
    """Args:
        overrides: a round's merged services map per role.
        role: the role whose services map changes.
        keys: the path below the services map that is set.
        value: what the path is set to.

    Returns:
        A deep copy of ``overrides`` with that one value replaced.
    """
    changed = copy.deepcopy(dict(overrides))
    node = changed[role]
    for key in keys[:-1]:
        node = node[key]
    node[keys[-1]] = value
    return changed


class TestWorkspaceRounds(unittest.TestCase):
    def test_each_workspace_round_deploys_every_partner_switched_on(self) -> None:
        for primary, index in _workspace_rounds():
            with self.subTest(primary=primary, round=index):
                self.assertEqual(
                    round_findings(primary, _overrides(primary, index)), []
                )

    def test_every_suite_runs_in_exactly_one_semaphore_round(self) -> None:
        declared = _declared_suites()
        self.assertIn(PROVISION, declared)
        self.assertEqual(suite_findings(declared, _semaphore_rounds()), [])

    def test_negative_control_a_suite_in_two_rounds_or_none_is_reported(self) -> None:
        rounds = _semaphore_rounds()
        home = next(index for index, suites in rounds.items() if PROVISION in suites)
        other = next(
            index for index, suites in rounds.items() if suites and index != home
        )
        doubled = {**rounds, other: (*rounds[other], PROVISION)}
        dropped = {**rounds, home: tuple(s for s in rounds[home] if s != PROVISION)}
        for case in (doubled, dropped):
            with self.subTest(rounds=case):
                self.assertEqual(
                    [
                        f.split(" ", 1)[0]
                        for f in suite_findings(_declared_suites(), case)
                    ],
                    [PROVISION],
                )

    def test_every_semaphore_variant_gets_a_job_of_its_own(self) -> None:
        count = len(_semaphore_rounds())
        self.assertEqual(own_job_findings(_semaphore_rows(), SEMAPHORE, count), [])

    def test_negative_control_a_missing_or_doubled_variant_row_is_reported(
        self,
    ) -> None:
        rows = list(_semaphore_rows())
        last = len(_semaphore_rounds()) - 1
        newest = [row for row in rows if row.get("variant") == last]
        cases = {
            "missing": [row for row in rows if row.get("variant") != last],
            "doubled": rows + newest,
        }
        for name, case in cases.items():
            with self.subTest(case=name):
                self.assertEqual(
                    [
                        f.split(":", 1)[0]
                        for f in own_job_findings(case, SEMAPHORE, last + 1)
                    ],
                    [f"{SEMAPHORE}#{last}"],
                )

    def test_every_provider_round_runs_the_provision_suite(self) -> None:
        rounds = {
            (primary, index): _overrides(primary, index)
            for primary, index in PROVIDER_ROUNDS
        }
        self.assertEqual(provider_findings(rounds), [])

    def test_negative_control_a_provider_round_without_semaphore_is_reported(
        self,
    ) -> None:
        for primary, index in PROVIDER_ROUNDS:
            with self.subTest(primary=primary):
                overrides = _switched(
                    _overrides(primary, index),
                    primary,
                    ("semaphore",),
                    {"enabled": False, "shared": False},
                )
                self.assertEqual(
                    provider_findings({(primary, index): overrides}),
                    [f"{primary}#{index}: the round deploys no {SEMAPHORE}"],
                )

    def test_negative_control_a_provider_round_without_provision_is_reported(
        self,
    ) -> None:
        rounds = _semaphore_rounds()
        without = next(
            index
            for index, suites in rounds.items()
            if suites and PROVISION not in suites
        )
        for primary, index in PROVIDER_ROUNDS:
            with self.subTest(primary=primary):
                overrides = _switched(
                    _overrides(primary, index),
                    SEMAPHORE,
                    ("semaphore", "workspaces", "suites"),
                    list(rounds[without]),
                )
                self.assertEqual(
                    len(provider_findings({(primary, index): overrides})), 1
                )

    def test_negative_control_a_provider_round_with_another_suite_is_reported(
        self,
    ) -> None:
        other = next(
            suite
            for suites in _semaphore_rounds().values()
            for suite in suites
            if suite != PROVISION
        )
        suites = [PROVISION, other]
        for primary, index in PROVIDER_ROUNDS:
            with self.subTest(primary=primary):
                overrides = _switched(
                    _overrides(primary, index),
                    SEMAPHORE,
                    ("semaphore", "workspaces", "suites"),
                    suites,
                )
                self.assertEqual(
                    provider_findings({(primary, index): overrides}),
                    [
                        f"{primary}#{index}: Semaphore runs {suites}, more than {PROVISION}"
                    ],
                )

    def test_negative_control_semaphore_without_openbao_is_reported(self) -> None:
        overrides = _switched(
            _overrides(SEMAPHORE, 0),
            SEMAPHORE,
            ("openbao",),
            {"enabled": False, "shared": False},
        )
        self.assertIn(
            f"{SEMAPHORE}: the round deploys no web-app-openbao",
            round_findings(SEMAPHORE, overrides),
        )

    def test_negative_control_semaphore_without_the_platform_fixture_is_reported(
        self,
    ) -> None:
        for primary, index in _workspace_rounds():
            with self.subTest(primary=primary, round=index):
                overrides = _switched(
                    _overrides(primary, index),
                    SEMAPHORE,
                    ("gitea",),
                    {"enabled": False, "shared": False},
                )
                self.assertIn(
                    f"{primary}: {SEMAPHORE} runs without Gitea, so the deploy fixture "
                    f"lists no platform host in workspaces.yml",
                    round_findings(primary, overrides),
                )

    def test_negative_control_incus_without_semaphore_is_reported(self) -> None:
        overrides = _switched(
            _overrides(INCUS, 0),
            INCUS,
            ("semaphore",),
            {"enabled": False, "shared": False},
        )
        self.assertIn(
            f"{INCUS}: the round deploys no {SEMAPHORE}",
            round_findings(INCUS, overrides),
        )

    def test_negative_control_switches_left_off_are_reported(self) -> None:
        cases = (
            ("web-app-keycloak", ("keycloak", "organizations", "enabled"), False),
            ("web-app-gitea", ("gitea", "workspaces", "enabled"), False),
            (SEMAPHORE, ("semaphore", "workspaces", "private_targets"), []),
            (SEMAPHORE, ("semaphore", "workspaces", "invite_client_id"), None),
            (INCUS, ("incus", "api", "allowed_sources"), []),
        )
        for role, keys, value in cases:
            with self.subTest(role=role, path=".".join(keys)):
                overrides = _switched(_overrides(INCUS, 0), role, keys, value)
                self.assertEqual(len(round_findings(INCUS, overrides)), 1)


if __name__ == "__main__":
    unittest.main()
