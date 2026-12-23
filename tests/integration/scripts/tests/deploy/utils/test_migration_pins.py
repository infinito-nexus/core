from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.github.variant.baseline import BASELINE_FLOOR
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._migration_helpers import (
    COMPAT,
    checkout_fixups,
    patched_compat,
    reread,
    stages_here,
)

PINNED = {
    "web-app-discourse": ("discourse", "ref"),
    "web-app-mediawiki": ("mediawiki", "version"),
}


def _services(root: Path, role: str) -> Path:
    return root / "roles" / role / ROLE_FILE_META_SERVICES


def _released(ref: str, role: str) -> str | None:
    """Args:
        ref: the release tag to read from.
        role: the role whose service metadata is read.

    Returns:
        the file at that release, or None when the tag is not fetched.
    """
    shown = subprocess.run(
        ["git", "show", f"{ref}:roles/{role}/{ROLE_FILE_META_SERVICES}"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return shown.stdout if shown.returncode == 0 else None


def _fixed(raw: str, texts: dict[str, str], compat: Path) -> dict[str, str]:
    """Args:
        raw: the scratch directory the baseline checkout lands in.
        texts: service metadata per role.
        compat: the compat.sh to run.

    Returns:
        the service metadata per role after the checkout fixups.
    """
    root = Path(raw) / "checkout"
    root.mkdir()
    stages_here(root)
    for role, text in texts.items():
        target = _services(root, role)
        target.parent.mkdir(parents=True)
        target.write_text(text, encoding="utf-8")
    result = checkout_fixups(root, compat)
    if result.returncode:
        raise AssertionError(result.stderr)
    return {role: reread(_services(root, role)) for role in texts}


def _pins(texts: dict[str, str]) -> dict[str, str]:
    return {
        role: load_yaml_str(texts[role])[service][key]
        for role, (service, key) in PINNED.items()
    }


class TestBaselinePinsFixed(unittest.TestCase):
    def _floor(self) -> dict[str, str]:
        texts = {role: _released(BASELINE_FLOOR, role) for role in PINNED}
        if None in texts.values():
            self.skipTest(f"{BASELINE_FLOOR} is not fetched")
        return texts

    def test_the_floor_release_deploys_no_moving_version(self) -> None:
        before = self._floor()
        with tempfile.TemporaryDirectory() as raw:
            after = _fixed(raw, before, COMPAT)
        self.assertRegex(_pins(after)["web-app-discourse"], r"^[0-9a-f]{40}$")
        self.assertRegex(_pins(after)["web-app-mediawiki"], r"^\d+\.\d+\.\d+$")

    def test_only_the_moving_line_changes(self) -> None:
        before = self._floor()
        with tempfile.TemporaryDirectory() as raw:
            after = _fixed(raw, before, COMPAT)
        for role, text in before.items():
            pairs = zip(text.splitlines(), after[role].splitlines(), strict=True)
            changed = [old.strip() for old, new in pairs if old != new]
            service, key = PINNED[role]
            moving = load_yaml_str(text)[service][key]
            with self.subTest(role=role):
                self.assertEqual(
                    [load_yaml_str(line) for line in changed], [{key: moving}]
                )

    def test_a_baseline_with_fixed_versions_stays_as_released(self) -> None:
        here = {role: read_text(str(_services(PROJECT_ROOT, role))) for role in PINNED}
        with tempfile.TemporaryDirectory() as raw:
            self.assertEqual(_fixed(raw, here, COMPAT), here)

    def test_negative_control_without_the_fixup_the_versions_keep_moving(
        self,
    ) -> None:
        source = read_text(str(COMPAT))
        dropped = source.replace("\tbaseline-pins-fixed\n", "")
        self.assertNotEqual(dropped, source)
        before = self._floor()
        with tempfile.TemporaryDirectory() as raw:
            _empty, compat = patched_compat(raw, dropped)
            after = _fixed(raw, before, compat)
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
