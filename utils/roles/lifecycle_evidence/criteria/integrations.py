from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.roles.lifecycle_evidence.criteria.cli import ENV_TEMPLATE as CLI_ENV
from utils.roles.lifecycle_evidence.criteria.cli import cli_scripts
from utils.roles.lifecycle_evidence.criteria.playwright import (
    ENV_TEMPLATE as PLAYWRIGHT_ENV,
)
from utils.roles.lifecycle_evidence.criteria.playwright import spec_files
from utils.roles.lifecycle_evidence.criteria.services import integrations
from utils.roles.lifecycle_evidence.model import (
    FAILED,
    MET,
    MISSING,
    Criterion,
    role_file,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def env_key(key: str) -> str:
    """
    Args:
        key: a service key of ``meta/services.yml``.

    Returns:
        Its ``<NAME>_SERVICE_ENABLED`` flag, built like ``service-gating.js``.
    """
    return re.sub(r"[^A-Z0-9]+", "_", key.upper()) + "_SERVICE_ENABLED"


def _existing(role_dir: Path, *relatives: str) -> list[Path]:
    return [role_dir / rel for rel in relatives if (role_dir / rel).is_file()]


def _own_tests(role_dir: Path) -> list[Path]:
    return [
        *spec_files(role_dir),
        *_existing(role_dir, CLI_ENV),
        *cli_scripts(role_dir),
    ]


def _gates_on(path: Path, key: str) -> bool:
    pattern = re.compile(
        rf"isServiceEnabled\(\s*['\"]{re.escape(key)}['\"]\s*\)"
        rf"|\b{env_key(key)}\b"
    )
    return bool(pattern.search(read_text(str(path))))


def _consumer_tests(peer_dir: Path, key: str, role: str) -> list[Path]:
    manifest = re.compile(rf"roles_with_service['\"]\s*,\s*['\"]{re.escape(key)}['\"]")
    envs = [
        env
        for env in _existing(peer_dir, PLAYWRIGHT_ENV, CLI_ENV)
        if manifest.search(read_text(str(env)))
    ]
    if envs:
        return envs
    named = re.compile(rf"(?<![\w-]){re.escape(role)}(?![\w-])")
    return [
        p
        for p in [*spec_files(peer_dir), *cli_scripts(peer_dir)]
        if named.search(read_text(str(p)))
    ]


def _test_of(role_dir: Path, key: str, peer_dir: Path) -> tuple[str, list[Path]] | None:
    own = [p for p in _own_tests(role_dir) if _gates_on(p, key)]
    if own:
        return role_dir.name, own
    peer = _consumer_tests(peer_dir, key, role_dir.name)
    return (peer_dir.name, peer) if peer else None


def integration_criterion(
    role_dir: Path, roles_dir: Path, ci_status: Callable[[str], str]
) -> Criterion:
    """
    Args:
        role_dir: the role directory.
        roles_dir: the directory holding every role.
        ci_status: role id to the status of its dedicated deploy jobs in the
            counted CI runs (:func:`utils.roles.lifecycle_evidence.criteria.ci.green`).

    Returns:
        The ``integrations`` criterion: every integration the role declares is
        exercised by a test, and the role owning that test ran green in the
        counted runs. A test of the role counts when a Playwright spec gates on
        the key (``isServiceEnabled`` or its ``<KEY>_SERVICE_ENABLED`` flag)
        or its CLI test (``templates/test.env.j2``, ``tests/e2e/cli/*.sh``) names
        that flag; a consumer test of the providing peer counts when the
        peer's ``playwright.env.j2`` or ``test.env.j2`` carries a
        ``roles_with_service`` manifest for the key, or a spec or CLI script
        of the peer names the role.
    """
    statuses: list[str] = []
    notes: list[str] = []
    links: list[str] = []
    for key, peer in integrations(role_dir, roles_dir):
        found = _test_of(role_dir, key, roles_dir / peer)
        if found is None:
            statuses.append(FAILED)
            notes.append(f"{key} ({peer}): no test of {role_dir.name} or {peer}")
            continue
        owner, tests = found
        status = ci_status(owner)
        statuses.append(status)
        notes.append(f"{key} ({peer}): test of {owner}, CI {status}")
        owner_dir = roles_dir / owner
        links.extend(
            role_file(owner_dir, p.relative_to(owner_dir).as_posix()) for p in tests
        )
    if not statuses:
        return Criterion("integrations", MET, "declares no integration", ())
    worst = next((s for s in (FAILED, MISSING) if s in statuses), MET)
    return Criterion(
        "integrations", worst, "; ".join(notes), tuple(dict.fromkeys(links))
    )
