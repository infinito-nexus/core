# covers: utils/roles/mapping.py utils/update/ref_pins.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.roles.mapping import ROLE_DIR_META_ADDONS, ROLE_FILE_META_SERVICES
from utils.update.ref_pins import located_refs, ref_moves


def _write_services(root: Path, services: str) -> Path:
    role = root / "roles" / "web-app-example"
    (role / ROLE_DIR_META_ADDONS).mkdir(parents=True)
    config = role / ROLE_FILE_META_SERVICES
    config.write_text(services, encoding="utf-8")
    return config


class TestLocatedRefs(unittest.TestCase):
    def test_branches_and_moving_refs_are_located_with_their_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _write_services(
                Path(tmpdir),
                "branch:\n"
                "  repository: https://example.test/branch.git\n"
                "  ref: main\n"
                "release:\n"
                "  repository: https://example.test/release.git\n"
                "  ref: v3.0.39\n"
                "  ref_kind: branch\n"
                "tag:\n"
                "  repository: https://example.test/tag.git\n"
                "  ref: v1.0.0\n",
            )
            found = [
                (ref.entity_path, ref.line, ref_moves(ref.ref, ref.entity))
                for ref in located_refs(config, ())
            ]
        self.assertEqual(
            found,
            [(("branch",), 3, True), (("release",), 6, True), (("tag",), 10, False)],
        )

    def test_a_ref_without_repository_lends_its_line_to_no_later_pin(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = _write_services(
                Path(tmpdir),
                "checkout:\n"
                "  ref: main\n"
                "app:\n"
                "  repository: https://example.test/app.git\n"
                "  ref: main\n",
            )
            found = [(ref.entity_path, ref.line) for ref in located_refs(config, ())]
        self.assertEqual(found, [(("app",), 5)])


if __name__ == "__main__":
    unittest.main()
