from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache.files import iter_project_files, read_text

from . import PROJECT_ROOT

FORBIDDEN = ("svc-net-wireguard", "wireguard_provider_scope")
NEUTRAL_FILES = (
    "utils/networks/render.py",
    "plugins/lookup/compose_networks.py",
    "plugins/lookup/container_networks.py",
    "plugins/lookup/service_resolvers.py",
)
NEUTRAL_ROLE = "roles/sys-svc-container"


def neutral_files() -> list[Path]:
    role = (PROJECT_ROOT / NEUTRAL_ROLE).as_posix() + "/"
    return sorted(
        [
            Path(path)
            for path in iter_project_files()
            if Path(path).as_posix().startswith(role)
        ]
        + [PROJECT_ROOT / name for name in NEUTRAL_FILES]
    )


def findings(files: dict[str, str]) -> list[str]:
    return [
        f"{label}:{number}: names {name}"
        for label, text in files.items()
        for number, line in enumerate(text.splitlines(), start=1)
        for name in FORBIDDEN
        if name in line
    ]


def _texts() -> dict[str, str]:
    return {
        path.relative_to(PROJECT_ROOT).as_posix(): read_text(str(path))
        for path in neutral_files()
    }


class TestContainerContractIsNeutral(unittest.TestCase):
    def test_the_lint_covers_the_container_base(self) -> None:
        self.assertIn(
            PROJECT_ROOT / NEUTRAL_ROLE / "templates" / "base.yml.j2", neutral_files()
        )

    def test_the_container_contract_is_neutral(self) -> None:
        self.assertEqual([], findings(_texts()))

    def test_a_planted_lookup_name_is_caught(self) -> None:
        base = f"{NEUTRAL_ROLE}/templates/base.yml.j2"
        planted = read_text(str(PROJECT_ROOT / base)) + (
            "\n    dns: {{ (lookup('wireguard_provider_scope', application_id)).dns }}\n"
        )
        self.assertTrue(findings({base: planted}))


if __name__ == "__main__":
    unittest.main()
