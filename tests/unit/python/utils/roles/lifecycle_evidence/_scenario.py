from __future__ import annotations

from typing import TYPE_CHECKING

from tests.unit.python.utils.roles.lifecycle_evidence._tree import (
    EMAIL,
    EMAIL_BLOCK,
    KEYCLOAK,
    SSO_BLOCK,
    Body,
    providers,
    role,
    spec,
    write,
)
from utils.roles.lifecycle_evidence.model import FAILED

if TYPE_CHECKING:
    from pathlib import Path

N = 2
DOMAIN = "infinito.nexus"
GATING_SPEC = spec("sso", "email")
SSO_SPEC = spec("sso")
DRIFT = "web-app-drift"
HOTFIXED = "web-app-hotfixed"
EXPECTED = {
    "web-app-alpha": "beta",
    "web-app-onemissing": None,
    DRIFT: None,
    "web-app-candidate": "stable",
    HOTFIXED: None,
    "web-app-red": None,
    "web-app-thin": None,
}
REPEATED = {DRIFT: [("beta", "integrations")], HOTFIXED: [("stable", "release")]}
DEMOTED = {DRIFT: "alpha", HOTFIXED: "rc"}
PRODUCTION = ("web-app-onemissing", "web-app-candidate", "web-app-hotfixed")
ROLES = (
    ("web-app-alpha", "alpha", GATING_SPEC, "# A\n"),
    ("web-app-onemissing", "beta", GATING_SPEC, "# O\n"),
    (DRIFT, "beta", SSO_SPEC, "# D\n"),
    ("web-app-candidate", "rc", GATING_SPEC, "# C\n"),
    ("web-app-hotfixed", "stable", GATING_SPEC, "# H\n"),
    ("web-app-red", "beta", GATING_SPEC, "# R\n"),
    ("web-app-thin", "alpha", GATING_SPEC, "# T\n"),
)
TAG = {"tag": "v1.0.0", "url": "https://tag/v1.0.0"}


def _job(role: str, run: int, state: str) -> dict:
    return {"state": state, "url": f"https://ci/run/{run}/{role}"}


def _approved_pull(number: int) -> dict:
    return {
        "number": number,
        "url": f"https://pr/{number}",
        "author": "bob",
        "approvals": [{"login": "alice", "association": "MEMBER", "bot": False}],
    }


def _ci_runs() -> list[dict]:
    green = [KEYCLOAK, EMAIL, *EXPECTED]
    newest = {
        r: _job(r, 3, "failure" if r == "web-app-red" else "success") for r in green
    }
    middle = {r: _job(r, 2, "success") for r in green if r != "web-app-thin"}
    oldest = {r: _job(r, 1, "failure") for r in green if r != "web-app-thin"}
    return [
        {"url": "https://ci/run/3", "outcomes": newest},
        {"url": "https://ci/run/2", "outcomes": middle},
        {"url": "https://ci/run/1", "outcomes": oldest},
    ]


def _releases() -> dict:
    hotfix = {"sha": "a" * 40, "url": "https://pr/9", "reason": "label 🚑 hotfix"}
    return {
        "web-app-candidate": {**TAG, "hotfixes": []},
        "web-app-hotfixed": {**TAG, "hotfixes": [hotfix]},
    }


def _failed_stages(pairs: list[tuple[str, str]]) -> dict[str, list[dict]]:
    stages: dict[str, list[dict]] = {}
    for stage, criterion in pairs:
        stages.setdefault(stage, []).append(
            {"name": criterion, "status": FAILED, "detail": "", "links": []}
        )
    return stages


def previous_plan(failed: dict[str, list[tuple[str, str]]]) -> dict:
    """
    Args:
        failed: role id to the ``(stage, criterion)`` pairs that failed in
            the previous wave.

    Returns:
        The previous wave's plan recording exactly those failures; an empty
        *failed* gives the plan a first wave passes.
    """
    return {
        "runs": N,
        "verdicts": [
            {
                "role": name,
                "current": "beta",
                "next": "rc",
                "proposed": None,
                "note": "",
                "stages": _failed_stages(pairs),
            }
            for name, pairs in failed.items()
        ],
    }


def build(roles_dir: Path, inventory: Path) -> dict:
    """
    Args:
        roles_dir: the empty roles tree to fill.
        inventory: the production inventory file to write.

    Returns:
        The recorded evidence matching the tree: every role in
        :data:`EXPECTED` with the stage the wave must propose for it.
    """
    providers(roles_dir)
    for name, stage, spec_text, readme in ROLES:
        role(roles_dir, name, stage, Body(SSO_BLOCK + EMAIL_BLOCK, spec_text, readme))
    hosts = "".join(
        f"        {r}:\n          hosts:\n            prod:\n" for r in PRODUCTION
    )
    write(inventory, f"all:\n  children:\n    web:\n      children:\n{hosts}")
    return {
        "ci_runs": _ci_runs(),
        "releases": _releases(),
        "pull_requests": {
            "web-app-candidate": [_approved_pull(7)],
            "web-app-hotfixed": [_approved_pull(8)],
        },
        "probes": {
            f"https://{r}.{DOMAIN}/": {"ok": True, "detail": "HTTP 200"}
            for r in PRODUCTION
        },
    }
