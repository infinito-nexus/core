from __future__ import annotations

import argparse
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.update import rolling
from utils.update.docker.selection import version_lines
from utils.update.inventory import IMAGE, REPOSITORY, SOURCE, iter_pins

SERVICES = """\
app:
  image: nginx
  version: latest # nocheck: rolling -- upstream moves latest
  repository: https://example.test/app.git
  ref: main
  ref_kind: branch
  nested:
    version: 9.9.9
db:
  image: postgres
  # nocheck: docker-version
  version: "16.4"
  repository: https://example.test/db.git
  ref: "{{ lookup('config', 'web-app-example', 'services.app.ref') }}"
sourced:
  repository: https://example.test/sourced.git
  ref: v3.0.39
  ref_kind: branch
  update:
    key: ref
    type: http_regex
    url: https://example.test/tags
    pattern: 'core (v[0-9.]+)'
"""


class TestDeclaredReason(unittest.TestCase):
    def test_the_reason_is_read_from_the_pin_line_or_the_line_above(self) -> None:
        lines = [
            "a: main # nocheck: rolling -- follows main",
            "# nocheck: rolling  follows the tip",
            "",
            "b: main",
            "c: v1.0.0 # nocheck: rolling",
            "d: main",
        ]
        self.assertEqual(
            [rolling.declared_reason(lines, number) for number in range(1, 7)],
            [
                "follows main",
                "follows the tip",
                "follows the tip",
                "follows the tip",
                "",
                "",
            ],
        )

    def test_an_unmarked_pin_or_a_line_outside_the_file_has_no_reason(self) -> None:
        lines = ["# nocheck: docker-version  frozen", "a: main"]
        self.assertEqual(
            [rolling.declared_reason(lines, number) for number in (2, 3)],
            [None, None],
        )


class TestSelected(unittest.TestCase):
    def test_each_mode_keeps_only_its_own_pins(self) -> None:
        self.assertEqual(
            [
                (pins, declared)
                for pins in rolling.MODES
                for declared in (False, True)
                if rolling.selected(pins, declared)
            ],
            [(rolling.FIXED, False), (rolling.ROLLING, True)],
        )

    def test_an_unknown_mode_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            rolling.selected("nightly", True)

    def test_the_cli_flag_has_no_default_and_names_itself_when_missing(self) -> None:
        parser = argparse.ArgumentParser()
        rolling.add_pins_argument(parser)
        stderr = io.StringIO()
        with (
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as raised,
        ):
            parser.parse_args([])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn(rolling.PINS_FLAG, stderr.getvalue())
        self.assertEqual(
            parser.parse_args([rolling.PINS_FLAG, rolling.ROLLING]).pins,
            rolling.ROLLING,
        )


class TestReleaseTags(unittest.TestCase):
    def test_only_releases_of_the_pins_own_flavor_count(self) -> None:
        tags = [
            "v37.5.0",
            "20260322",
            "sha-7883e13",
            "sha-7883e13-server",
            "rust-26.04-20261208",
            "act-22.04",
            "v3.0.40-rc.1",
            "latest",
        ]
        self.assertEqual(
            (
                rolling.release_tags(tags, "latest"),
                rolling.release_tags(tags, "sha-88a98f4-server"),
                rolling.release_tags(tags, "v3.0.39"),
                rolling.release_tags(tags, "v3.0.39-rc.1"),
            ),
            (
                ["v37.5.0", "20260322"],
                ["v37.5.0", "20260322"],
                ["v37.5.0", "20260322"],
                ["v3.0.40-rc.1"],
            ),
        )


class TestVersionLines(unittest.TestCase):
    def test_only_a_service_level_version_key_is_found(self) -> None:
        self.assertEqual(version_lines(SERVICES.splitlines()), {"app": 3, "db": 12})


class TestInventory(unittest.TestCase):
    def test_every_kind_is_found_with_its_line_and_whether_it_moves(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config = root / "roles" / "web-app-example" / ROLE_FILE_META_SERVICES
            config.parent.mkdir(parents=True)
            config.write_text(SERVICES, encoding="utf-8")
            found = sorted(
                (pin.kind, pin.line, pin.value, pin.moving)
                for pin in iter_pins(root, [])
            )
        self.assertEqual(
            found,
            [
                (IMAGE, 3, "latest", True),
                (IMAGE, 12, "16.4", False),
                (REPOSITORY, 5, "main", True),
                (SOURCE, 17, "v3.0.39", True),
            ],
        )


if __name__ == "__main__":
    unittest.main()
