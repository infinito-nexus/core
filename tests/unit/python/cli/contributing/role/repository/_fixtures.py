from __future__ import annotations

import contextlib
import copy
import tempfile
import unittest.mock as mock
from pathlib import Path

from cli.contributing.role.repository import render as repository
from cli.contributing.role.repository.manifest import validate
from cli.contributing.role.skeleton import render as skeleton
from cli.contributing.role.verify import hashes
from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text

COMMIT = "89abcdef0123456789abcdef0123456789abcdef"
OTHER_COMMIT = "0123456789abcdef0123456789abcdef01234567"
CORE = {
    "repository": "https://github.com/infinito-nexus/core",
    "version": "v17.0.0",
    "commit": COMMIT,
}
APPLICATION = {
    "role": "web-app-notesexample",
    "type": "application",
    "description": "Self-hosted note taking web application",
    "license": "MIT",
    "maintainer": "infinito-nexus",
    "year": 2026,
    "core": CORE,
    "application": {
        "homepage": "https://example.org/",
        "license": "Apache-2.0",
        "image": "ghcr.io/example/notes:1.2.3",
        "port": 8080,
    },
}
SYSTEM_SERVICE = {
    "role": "svc-ctl-cln-notesexample",
    "type": "system-service",
    "description": "Cleanup routine for stale note exports",
    "license": "AGPL-3.0-only",
    "maintainer": "infinito-nexus",
    "year": 2026,
    "required_by": {"categories": ["web"]},
    "core": CORE,
}
DEV_APPLICATION = {
    **APPLICATION,
    "role": "dev-notesapp",
    "required_by": {"roles": ["web-app-nextcloud"]},
}
USER = {
    **SYSTEM_SERVICE,
    "role": "user-notesreader",
    "type": "user",
    "description": "Account for reading exported notes",
    "license": "BSD-3-Clause",
}
TOOLING = {
    **SYSTEM_SERVICE,
    "role": "dev-notesexample",
    "type": "tooling",
    "description": "Toolchain for building note exports",
    "license": "Apache-2.0",
}
BASES = {base["type"]: base for base in (APPLICATION, SYSTEM_SERVICE, USER, TOOLING)}


def data(base: dict, **overrides) -> dict:
    out = copy.deepcopy(base)
    out.update(overrides)
    return out


def manifest(base: dict, **overrides):
    parsed, errors = validate(data(base, **overrides))
    if errors:
        raise AssertionError(errors)
    return parsed


def fields_of(errors: list[str]) -> list[str]:
    return [error.split(":", 1)[0] for error in errors]


class RepositoryCase:
    in_tree: tuple[Path, ...] = ()
    listed: frozenset[str] = frozenset()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / "repository"
        self.templates = {
            COMMIT: read_text(str(PROJECT_ROOT / repository.CALLER_TEMPLATE))
        }
        patcher = mock.patch.object(
            hashes,
            "caller_template",
            side_effect=lambda _root, commit: self.templates.get(commit),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _roles(self):
        return iter(self.in_tree)

    @contextlib.contextmanager
    def core(self):
        with (
            mock.patch.object(repository, "iter_role_dirs", side_effect=self._roles),
            mock.patch.object(repository, "registry_roles", return_value=self.listed),
            mock.patch.object(skeleton, "iter_role_dirs", side_effect=self._roles),
            mock.patch.object(skeleton, "iter_subnets", side_effect=lambda: iter([])),
            mock.patch.object(
                skeleton, "suggest_single_ports", return_value=([7990], 0)
            ),
        ):
            yield

    def render(self, parsed, *, force: bool = False) -> Path:
        with self.core():
            return repository.render(parsed, self.target, force=force)
