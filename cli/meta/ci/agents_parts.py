"""Keep the matrix rows the agents bundle deploys, each with the part it runs on.

``call-test-agents-local.yml`` cuts the bundle into parts that each fit into
one deploy. A part deploys every role of a round at one variant, so a row
``role#variant`` tests what it names only on a part whose round of that index
deploys the role at that variant. Every other row belongs to
``call-test-deploy.yml``.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, NamedTuple

from cli.administration.deploy.development.inventory.planner import (
    plan_dev_inventory_matrix,
)
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.github.variant import selection
from utils.roles.mapping import ROLE_FILE_PLAYWRIGHT_SPEC

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from typing import Any

WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "call-test-agents-local.yml"
JOB = "agents-local"
ROLES = PROJECT_ROOT / "roles"
EVERY_APP = "__ALL__"


class Part(NamedTuple):
    """One round of one part.

    ``name`` is what the workflow calls the part, ``apps`` are the bundle
    apps it names, ``deployed`` is every role the round deploys for them.
    """

    name: str
    apps: tuple[str, ...]
    deployed: tuple[str, ...]


def parts() -> list[tuple[str, tuple[str, ...]]]:
    """Return the name and the apps of every part, as the workflow orders them."""
    rows = load_yaml_any(str(WORKFLOW))["jobs"][JOB]["strategy"]["matrix"]["include"]
    return [(row["part"], tuple(row["apps"].split(","))) for row in rows]


@functools.cache
def places() -> dict[tuple[str, int], Part]:
    """Return the part that tests each ``(role, variant)`` of the bundle.

    A part that names the role goes before one that only pulls it in.
    """
    named: dict[tuple[str, int], Part] = {}
    pulled: dict[tuple[str, int], Part] = {}
    for name, apps in parts():
        for index, _dir, variants, include, _purge in plan_dev_inventory_matrix(
            roles_dir=str(ROLES), primary_apps=apps, base_inventory_dir="plan"
        ):
            part = Part(name=name, apps=apps, deployed=tuple(include))
            for role in include:
                if variants.get(role, 0) == index:
                    found = named if role in apps else pulled
                    found.setdefault((role, index), part)
    return pulled | named


def has_browser_spec(role: str) -> bool:
    """Return whether *role* ships a Playwright spec.

    Args:
        role: the role id.
    """
    return (ROLES / role / ROLE_FILE_PLAYWRIGHT_SPEC).is_file()


def held(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return the rows a part deploys, each with what is deployed beside it.

    Args:
        rows: discovery rows, as ``cli.meta.ci.matrix.candidates`` returns them.

    Returns:
        The kept rows. A row runs the browser specs of its own role only, so
        a role that ships one is neither covered by another row nor a clone.
    """
    kept = []
    for row in rows:
        part = places().get((row["name"], row.get("variant") or 0))
        if part is None:
            continue
        alone = {"covered_by": 0, "clone": False}
        kept.append(
            {
                **row,
                "deployed": part.deployed,
                **(alone if has_browser_spec(row["name"]) else {}),
            }
        )
    return kept


def placed(entries: Iterable[Mapping[str, str]]) -> list[dict[str, str]]:
    """Return matrix entries with the part to deploy and whether a spec runs.

    Args:
        entries: matrix entries of rows :func:`held` kept.
    """
    kept = []
    for entry in entries:
        part = places()[entry["apps"], int(entry["variant"] or 0)]
        kept.append(
            {
                **entry,
                "bundle_part": part.name,
                "bundle_apps": ",".join(part.apps),
                "browser_spec": (
                    "true" if has_browser_spec(entry["apps"]) else "false"
                ),
            }
        )
    return kept


def refuse(tokens: str) -> None:
    """Abort when a person names a row no part deploys.

    Args:
        tokens: the selection tokens the person typed, role ids decoded.

    Raises:
        SystemExit: at least one token names an app or a variant outside of
            the bundle; all of them are named.
    """
    if tokens.strip().upper() == EVERY_APP:
        return
    roles = {role for role, _variant in places()}
    outside = [
        selection.describe(pin)
        for pin in selection.parse_list(tokens)
        if pin.app not in roles
        or any((pin.app, variant) not in places() for variant in pin.variants)
    ]
    if outside:
        raise SystemExit(
            f"not deployed by the agents bundle: {', '.join(outside)}; "
            f"call-test-deploy.yml tests what the bundle does not hold"
        )
