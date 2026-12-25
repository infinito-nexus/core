"""Lint that every key declared in `roles/*/templates/playwright.env.j2`
is actually consumed by at least one Playwright JS file.

Two failure modes are collected and reported as one aggregated list:

* A role ships ``templates/playwright.env.j2`` but no
  ``tests/e2e/playwright/playwright.spec.js`` next to it. The env file would render
  variables that nothing in the role's spec can read — likely a
  half-finished port.
* A specific ``KEY=`` declaration in the env file is never referenced
  via ``process.env.KEY`` (or ``process.env["KEY"]`` /
  ``process.env['KEY']``) by any JS file under the role's ``files/``
  tree or by the shared helpers in
  ``roles/test-e2e-playwright/files/*.js`` (e.g. ``service-gating.js``
  consumes the ``<X>_SERVICE_ENABLED`` flags). The shared dir is
  scanned so per-role specs that delegate gating to the helper still
  count their flags as used.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.files import iter_project_files, read_text
from utils.roles.mapping import ROLE_FILE_PLAYWRIGHT_SPEC

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterable

_KEY_LHS_RE = re.compile(r"^([A-Z_][A-Z0-9_]*)\s*=")

_DYNAMIC_KEY_SUFFIXES: tuple[str, ...] = ("_SERVICE_ENABLED",)

_RUNTIME_KEYS: frozenset[str] = frozenset({"NODE_TLS_REJECT_UNAUTHORIZED"})


def _is_implicitly_consumed(key: str) -> bool:
    if key in _RUNTIME_KEYS:
        return True
    return any(key.endswith(suffix) for suffix in _DYNAMIC_KEY_SUFFIXES)


def _extract_env_keys(env_text: str) -> list[str]:
    """Return the ordered list of `KEY=` declarations in a
    `playwright.env.j2` body.

    Skips:
    * blank lines and ``#`` comments,
    * Jinja control / comment lines (``{% ... %}`` / ``{# ... #}``).
    A line that begins with a Jinja expression like ``{{ … }}`` is
    not a declaration and gets ignored as well.
    """
    keys: list[str] = []
    for line in env_text.splitlines():
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith(("{%", "{#")):
            continue
        m = _KEY_LHS_RE.match(stripped)
        if m:
            keys.append(m.group(1))
    return keys


def _key_referenced(key: str, sources: Iterable[str]) -> bool:
    """Return True iff *key* appears as ``process.env.<KEY>``,
    ``process.env["<KEY>"]`` / ``process.env['<KEY>']``, or via the
    shared ``readEnv("<KEY>")`` / ``readEnv('<KEY>')`` wrapper
    (defined in ``roles/test-e2e-playwright/files/personas/utils/env.js``
    and used by every persona helper) in any source."""
    quoted = re.escape(key)
    pattern = re.compile(
        r"process\.env\.(?:"
        + quoted
        + r"\b|\[\s*['\"]"
        + quoted
        + r"['\"]\s*\])"
        + r"|readEnv\(\s*['\"]"
        + quoted
        + r"['\"]\s*\)"
    )
    return any(pattern.search(text) for text in sources)


def _read_js_sources(directory: Path) -> list[str]:
    dir_prefix = str(directory) + "/"
    return [
        read_text(p)
        for p in sorted(iter_project_files(extensions=(".js",)))
        if p.startswith(dir_prefix)
    ]


def _role_js_sources(role_dir: Path) -> list[str]:
    return _read_js_sources(role_dir / "files") + _read_js_sources(
        role_dir / Path(ROLE_FILE_PLAYWRIGHT_SPEC).parent
    )


class TestPlaywrightEnvKeysUsed(unittest.TestCase):
    def test_env_keys_referenced_in_specs(self):  # nocheck: test.text-presence -- policy lint over every playwright.env.j2  # fmt: skip
        root = PROJECT_ROOT
        roles_dir = root / "roles"
        shared_helpers_dir = roles_dir / "test-e2e-playwright" / "files"
        shared_sources: list[str] = (
            _read_js_sources(shared_helpers_dir) if shared_helpers_dir.is_dir() else []
        )

        missing_specs: list[str] = []
        unreferenced_keys: list[str] = []

        for env_path in sorted(roles_dir.glob("*/templates/playwright.env.j2")):
            # nocheck: project-root-import  walking from a discovered glob match (<role>/templates/...) up to its role dir, not the repo root
            role_dir = env_path.parents[1]
            role_name = role_dir.name
            spec_path = role_dir / ROLE_FILE_PLAYWRIGHT_SPEC
            env_rel = env_path.relative_to(root).as_posix()
            spec_rel = spec_path.relative_to(root).as_posix()

            if not spec_path.is_file():
                missing_specs.append(
                    f"{role_name}: {env_rel} exists but {spec_rel} is missing"
                )
                continue

            keys = _extract_env_keys(read_text(str(env_path)))
            if not keys:
                continue

            sources = _role_js_sources(role_dir) + shared_sources

            for key in keys:
                if _is_implicitly_consumed(key):
                    continue
                if not _key_referenced(key, sources):
                    unreferenced_keys.append(
                        f"{role_name}: env key '{key}' from {env_rel} "
                        f"is never read via process.env in any .js under "
                        f"{role_dir.relative_to(root).as_posix()}/files/, "
                        f"{role_dir.relative_to(root).as_posix()}/"
                        f"{Path(ROLE_FILE_PLAYWRIGHT_SPEC).parent.as_posix()}/ "
                        f"or roles/test-e2e-playwright/files/"
                    )

        report: list[str] = []
        if missing_specs:
            report.append(
                f"{len(missing_specs)} role(s) ship a playwright.env.j2 without "
                f"a sibling playwright.spec.js:"
            )
            report.extend(f"- {m}" for m in missing_specs)
        if unreferenced_keys:
            report.append(
                f"{len(unreferenced_keys)} env key(s) declared but not consumed:"
            )
            report.extend(f"- {k}" for k in unreferenced_keys)
        if report:
            self.fail("\n".join(report))


if __name__ == "__main__":
    unittest.main()
