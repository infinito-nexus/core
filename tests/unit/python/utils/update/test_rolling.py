# covers: group_vars/** roles/** utils/update/rolling.py
from __future__ import annotations

import argparse
import contextlib
import io
import os
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from tests.unit.python.utils.update.test_docker_compose import _registry, _write
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.update import docker, inventory, rolling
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


class TestDropMarker(unittest.TestCase):
    def test_only_a_comment_naming_rolling_alone_is_dropped(self) -> None:
        self.assertEqual(
            [
                rolling.drop_marker(line)
                for line in (
                    "ref: v1 # nocheck: rolling -- follows tip",
                    "ref: v1 # nocheck: rolling, url -- shared",
                    "ref: v1 # nocheck: rolling -- tip # nocheck: url -- probes",
                    "ref: v1 # nocheck: url -- probes # nocheck: rolling -- tip",
                    "ref: v1 # nocheck: rolling-x -- other rule",
                )
            ],
            [
                "ref: v1",
                "ref: v1 # nocheck: rolling, url -- shared",
                "ref: v1 # nocheck: rolling -- tip # nocheck: url -- probes",
                "ref: v1 # nocheck: url -- probes",
                "ref: v1 # nocheck: rolling-x -- other rule",
            ],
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

    def test_a_commit_build_is_no_release_even_for_a_commit_pin(self) -> None:
        self.assertEqual(
            (
                rolling.release_tags(["sha-7883e13", "sha-1abdca4"], "sha-7883e13"),
                rolling.release_tags(["sha-1abdca4", "0.3.3"], "sha-7883e13"),
            ),
            ([], ["0.3.3"]),
        )


class TestVersionLines(unittest.TestCase):
    def test_only_a_service_level_version_key_is_found(self) -> None:
        self.assertEqual(version_lines(SERVICES.splitlines()), {"app": 3, "db": 12})

    def test_a_service_indented_by_four_spaces_is_found_too(self) -> None:
        lines = [
            "app:",
            "    image: nginx",
            "    multi_proxy:",
            "      version: 9.9.9",
            "    version: latest",
        ]
        self.assertEqual(version_lines(lines), {"app": 5})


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
                (SOURCE, 17, "v3.0.39", False),
            ],
        )

    def test_the_images_of_a_role_nobody_maintains_are_left_out(self) -> None:
        image = "app:\n  image: acme/app\n  version: 1.0.0\n  lifecycle: {}\n"
        for lifecycle, found in (("beta", ["1.0.0"]), ("deprecated", [])):
            with (
                self.subTest(lifecycle=lifecycle),
                tempfile.TemporaryDirectory() as tmpdir,
            ):
                root = Path(tmpdir)
                config = root / "roles" / "web-app-app" / ROLE_FILE_META_SERVICES
                config.parent.mkdir(parents=True)
                config.write_text(image.format(lifecycle), encoding="utf-8")
                self.assertEqual(found, [pin.value for pin in iter_pins(root, [])])

    def _commit_pin_tags(self, contains: bool) -> list[str]:
        sha = "9776c1d021696e5bfdb8857093b8434063bc6ae1"
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config = root / "roles" / "web-app-example" / ROLE_FILE_META_SERVICES
            config.parent.mkdir(parents=True)
            config.write_text(
                f"app:\n  repository: https://example.test/app.git\n  ref: {sha}\n",
                encoding="utf-8",
            )
            with (
                mock.patch.object(
                    inventory,
                    "git_ls_remote_tags",
                    return_value=["v0.7.0", "v0.8.0", "v0.9.0-rc.1"],
                ),
                mock.patch.object(
                    inventory, "release_contains", return_value=contains
                ) as release_contains,
            ):
                (pin,) = iter_pins(root, [])
                tags = pin.tags()
        release_contains.assert_called_once_with(
            "https://example.test/app.git", sha, "v0.8.0"
        )
        return tags

    def test_a_commit_pin_counts_only_a_release_that_contains_it(self) -> None:
        self.assertEqual(
            (self._commit_pin_tags(True), self._commit_pin_tags(False)),
            (["v0.8.0"], []),
        )


class TestComposeRollingSplit(unittest.TestCase):
    def _moves(self, pins: str, worker: str) -> dict[str, str]:
        split = (
            "services:\n"
            "  api:\n"
            "    image: acme/api:1.0.0 # nocheck: rolling -- follows the edge channel\n"
            "  worker:\n"
            f"    image: acme/worker:{worker}\n"
        )
        published = {
            "acme/api": ["1.0.0", "1.0.1"],
            "acme/worker": ["1.0.0", "1.0.1", "2.0.0", "2.0.1"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "ops/split.yml", split)
            with (
                mock.patch.dict(os.environ, {"INFINITO_WORKER_FETCH": "2"}),
                _registry(published),
            ):
                updates = docker.find_outdated_compose_updates(
                    root, ["ops/split.yml"], pins
                )
        return {update.entry.service: update.latest for update in updates}

    def test_each_run_moves_only_the_pins_of_its_mode(self):
        self.assertEqual(
            (
                self._moves(rolling.FIXED, worker="2.0.0"),
                self._moves(rolling.ROLLING, worker="2.0.0"),
            ),
            ({"worker": "2.0.1"}, {"api": "1.0.1"}),
        )

    def test_a_release_group_spanning_both_modes_moves_in_neither(self):
        with contextlib.redirect_stderr(io.StringIO()):
            moves = (
                self._moves(rolling.FIXED, worker="1.0.0"),
                self._moves(rolling.ROLLING, worker="1.0.0"),
            )
        self.assertEqual(moves, ({}, {}))


if __name__ == "__main__":
    unittest.main()
