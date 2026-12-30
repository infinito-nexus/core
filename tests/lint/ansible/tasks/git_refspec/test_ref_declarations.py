from __future__ import annotations

import unittest
from typing import Any

from utils.cache.yaml import load_yaml_any
from utils.git_refspec import REF_COMMIT_KEY, REF_KIND_KEY, REF_KINDS, full_commit
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

REF_KEYS = ("ref", "source_version")
SHA = "b" * 40


def _commit_problems(config: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    try:
        full_commit(str(config[REF_COMMIT_KEY]), REF_COMMIT_KEY)
    except ValueError as exc:
        problems.append(str(exc))
    if config.get(REF_KIND_KEY) != "tag":
        problems.append(f"{REF_COMMIT_KEY} without {REF_KIND_KEY} 'tag'")
    return problems


def _kind_problems(config: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    kind = config[REF_KIND_KEY]
    if kind not in REF_KINDS:
        problems.append(f"{REF_KIND_KEY} {kind!r} is not {' or '.join(REF_KINDS)}")
    if not any(config.get(key) for key in REF_KEYS):
        problems.append(f"{REF_KIND_KEY} without {' or '.join(REF_KEYS)}")
    return problems


def kind_offenders(services: Any) -> list[tuple[str, str]]:
    """Args:
        services: a parsed ``meta/services.yml``.

    Returns:
        ``(entity, problem)`` of every invalid ``ref_kind`` or ``ref_commit``.
    """
    found: list[tuple[str, str]] = []
    if not isinstance(services, dict):
        return found
    for entity, config in services.items():
        if not isinstance(config, dict):
            continue
        if REF_COMMIT_KEY in config:
            found += [(str(entity), problem) for problem in _commit_problems(config)]
        if REF_KIND_KEY in config:
            found += [(str(entity), problem) for problem in _kind_problems(config)]
    return found


class TestRefDeclarations(unittest.TestCase):
    def test_every_declared_ref_kind_is_valid(self) -> None:
        findings: list[str] = []
        for config_path in sorted(
            (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_SERVICES}")
        ):
            role = config_path.parts[-3]
            for entity, problem in kind_offenders(load_yaml_any(str(config_path))):
                findings.append(f"- {role}/{entity}: {problem}")

        self.assertEqual(findings, [], "\n".join(findings))

    def test_invalid_ref_kind_is_found(self) -> None:
        services = {
            "bigbluebutton": {"ref": "v3.0.39", REF_KIND_KEY: "release"},
            "orphan": {"image": "nginx", REF_KIND_KEY: "tag"},
        }
        self.assertEqual(
            [entity for entity, _ in kind_offenders(services)],
            ["bigbluebutton", "orphan"],
        )

    def test_invalid_ref_commit_is_found(self) -> None:
        services = {
            "short": {"ref": "v1", REF_KIND_KEY: "tag", REF_COMMIT_KEY: SHA[:7]},
            "branch": {"ref": "main", REF_KIND_KEY: "branch", REF_COMMIT_KEY: SHA},
            "unkinded": {"ref": "v1", REF_COMMIT_KEY: SHA},
        }
        self.assertEqual(
            [entity for entity, _ in kind_offenders(services)],
            ["short", "branch", "unkinded"],
        )

    def test_valid_ref_kinds_pass(self) -> None:
        services = {
            "bigbluebutton": {"ref": "v3.0.39", REF_KIND_KEY: "branch"},
            "hugo": {"source_version": "v0.165.0", REF_KIND_KEY: "tag"},
            "worldmonitor": {"ref": SHA, REF_KIND_KEY: "commit"},
            "bound": {"ref": "v2.11.11", REF_KIND_KEY: "tag", REF_COMMIT_KEY: SHA},
            "postgres": {"image": "postgres"},
        }
        self.assertEqual(kind_offenders(services), [])


if __name__ == "__main__":
    unittest.main()
