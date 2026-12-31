"""Which swarm rows run as several jobs, and what keeps these together.

A swarm row deploys the tree under test twice and tests after each deploy; an
upgrade row deploys its baseline before that. A role gives a variant whose row
is too long for one job its number of jobs under ``swarm.jobs`` in its
``meta/tests.yml``; the first two share the row on the same axes:

* ``first`` runs the first deploy with all its tests, and ends;
* ``second`` leaves those tests to ``first``, then runs the second deploy with
  its tests. A role whose Playwright suite plants something in the first deploy
  that it reads after the second says so with ``swarm.spans_deploys``, and
  its suite runs in both deploys of ``second``.

A row whose ``second`` is still too long gets one job more: ``third`` deploys
what ``second`` deploys, and the two share the tests of the second deploy.
``second`` runs the browser tests, ``third`` the CLI tests and the detached
services.

Browser suites that still do not fit move to jobs of their own, listed per
variant under ``swarm.browser_jobs`` and counted in ``swarm.jobs``: each entry
names the services whose suites it runs under ``suites`` and the deploy it runs
them ``after``, ``first`` or ``second``. The job that held them skips exactly
those, and every such job also runs the suite of the identity provider, which
creates the users the others sign in with.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.registry import (
    build_service_registry_from_roles_dir,
)
from utils.roles.applications.topics import provider_of
from utils.roles.mapping import ROLE_FILE_META_TESTS
from utils.roles.meta_lookup import get_role_provides
from utils.symbol_glossary import to_emoji

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

FIRST = "first"
SECOND = "second"
THIRD = "third"
PARTS = (FIRST, SECOND)
BROWSER_PARTS = ("fourth", "fifth", "sixth")
ALL_PARTS = (*PARTS, THIRD, *BROWSER_PARTS)
SHARES = {len(share): share for share in (PARTS, (*PARTS, THIRD))}
WHOLE = ("",)
PART_GLYPH_WORDS = {f"{part}_job": part for part in ALL_PARTS}
SSO_SERVICE = "sso"


def part_glyph(part: str) -> str:
    """Args:
    part: one of :data:`ALL_PARTS`, empty for a whole row.
    """
    return "".join(
        to_emoji(word) for word, name in PART_GLYPH_WORDS.items() if name == part
    )


def _section(app: str, name: str, root: Path) -> Mapping[str, Any]:
    tests = load_yaml_any(
        str(root / "roles" / app / ROLE_FILE_META_TESTS), default_if_missing={}
    )
    return (tests or {}).get(name) or {}


def declared_jobs(app: str, root: Path = PROJECT_ROOT) -> Mapping[int, int]:
    """Args:
        app: the role id.
        root: the checkout whose roles are read.

    Returns:
        the number of jobs per variant whose swarm row *app* splits.
    """
    return _section(app, "swarm", root).get("jobs") or {}


def browser_jobs(
    app: str, variant: str, root: Path = PROJECT_ROOT
) -> dict[str, Mapping[str, Any]]:
    """Args:
        app: the role id.
        variant: the row's variant index.
        root: the checkout whose roles are read.

    Returns:
        the declared jobs of that row that run moved browser suites, by part.
    """
    declared = _section(app, "swarm", root).get("browser_jobs") or {}
    jobs = declared.get(int(variant)) or []
    return dict(zip(BROWSER_PARTS, jobs, strict=False))


def job_suites(
    app: str, variant: str, part: str, root: Path = PROJECT_ROOT
) -> list[str]:
    """Args:
        app: the role id.
        variant: the row's variant index.
        part: one of :data:`BROWSER_PARTS`.
        root: the checkout whose roles are read.

    Returns:
        the roles whose browser suites that job runs.

    Raises:
        ValueError: when no role provides a listed service, since its suite
            would run in no job.
    """
    registry = build_service_registry_from_roles_dir(root / "roles")
    roles = {
        service: provider_of(service, registry)
        for service in browser_jobs(app, variant, root)[part]["suites"]
    }
    unknown = [service for service, role in roles.items() if not role]
    if unknown:
        raise ValueError(
            f"{app} variant {variant}: no role provides {', '.join(unknown)}"
        )
    return list(roles.values())


def moved_suites(
    app: str, variant: str, after: str, root: Path = PROJECT_ROOT
) -> list[str]:
    """Args:
        app: the role id.
        variant: the row's variant index.
        after: :data:`FIRST` or :data:`SECOND` deploy.
        root: the checkout whose roles are read.

    Returns:
        the roles whose browser suites jobs of their own run after that deploy.
    """
    return [
        suite
        for part, job in browser_jobs(app, variant, root).items()
        if job["after"] == after
        for suite in job_suites(app, variant, part, root)
    ]


def sign_in_roles(apps: Iterable[str], root: Path = PROJECT_ROOT) -> list[str]:
    """Args:
        apps: the roles a round deploys.
        root: the checkout whose roles are read.

    Returns:
        those that provide the sign-in, whose suite creates the users.
    """
    return [
        app
        for app in apps
        if get_role_provides(root / "roles" / app, role_name=app) == SSO_SERVICE
    ]


def prune_floor(app: str, variant: str, root: Path = PROJECT_ROOT) -> int | None:
    """Args:
        app: the role id.
        variant: the row's variant index.
        root: the checkout whose roles are read.

    Returns:
        the free MiB below which a deploy without tests cleans Docker up in
        that row, None for the floor of a server.
    """
    return (_section(app, "swarm", root).get("prune_floor_mib") or {}).get(int(variant))


def spanning_roles(apps: Iterable[str], root: Path = PROJECT_ROOT) -> list[str]:
    """Args:
        apps: the roles a round deploys.
        root: the checkout whose roles are read.

    Returns:
        those whose Playwright suite reads after the second deploy what it
        planted after the first.
    """
    return [app for app in apps if _section(app, "swarm", root).get("spans_deploys")]


def parts_of(app: str, variant: str, mode: str) -> tuple[str, ...]:
    """Args:
        app: the role id.
        variant: the row's comma-separated variant indices.
        mode: the deploy mode of the row.

    Returns:
        as many of :data:`ALL_PARTS` as the role declares for the row: one of
        :data:`BROWSER_PARTS` per browser job and one of :data:`SHARES` for the
        others; :data:`WHOLE` for every other row.

    Raises:
        ValueError: when no share has the number of jobs left beside the
            browser jobs, since a test would run in no job.
    """
    if mode != "swarm" or not variant.isdigit():
        return WHOLE
    jobs = declared_jobs(app).get(int(variant))
    if jobs is None:
        return WHOLE
    moved = browser_jobs(app, variant)
    if jobs - len(moved) not in SHARES:
        raise ValueError(
            f"{app} variant {variant}: swarm.jobs is {jobs} with {len(moved)} "
            f"browser jobs; the others must be {' or '.join(map(str, SHARES))}"
        )
    return (*SHARES[jobs - len(moved)], *moved)


def ends_after_first(app: str, variant: str, part: str) -> bool:
    """Args:
        app: the role id.
        variant: the row's variant index.
        part: the job of the row, empty for a whole row.

    Returns:
        whether that job ends with the tests of the first deploy.
    """
    if part in BROWSER_PARTS:
        return browser_jobs(app, variant)[part]["after"] == FIRST
    return part == FIRST


def without_lone_parts(
    chunks: Sequence[Sequence[Mapping[str, str]]],
) -> list[list[Mapping[str, str]]]:
    """Args:
        chunks: the chunks a budget or an offset cut out of the sweep.

    Returns:
        *chunks* without every part that misses another part of its row, so a
        row runs with all its parts or not at all.
    """
    held: dict[str, set[str]] = {}
    for chunk in chunks:
        for entry in chunk:
            held.setdefault(entry["row"], set()).add(entry["part"])
    return [
        [
            entry
            for entry in chunk
            if not entry["part"]
            or held[entry["row"]]
            == set(parts_of(entry["apps"], entry["variant"], entry["mode"]))
        ]
        for chunk in chunks
    ]
