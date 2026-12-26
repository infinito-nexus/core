# covers: utils/cache/yaml.py utils/github/variant/baseline.py utils/github/variant/markers.py utils/github/variant/migration.py utils/roles/mapping.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml
from utils.github.variant import baseline, markers, migration
from utils.roles.mapping import ROLE_FILE_META_MIGRATION

_TAGS = ("v1.0.0", "v1.1.0", "v2.0.0", "v2.1.0", "v3.0.0")

_HISTORY = {
    "v1.0.0": {"db": {"image": "postgres", "version": "16"}},
    "v1.1.0": {"db": {"image": "postgres", "version": "16"}},
    "v2.0.0": {"db": {"image": "postgres", "version": "17"}},
    "v2.1.0": {"db": {"image": "postgres", "version": "17"}},
    "v3.0.0": {"db": {"image": "postgres", "version": "19"}},
}

_CURRENT = {"db": {"image": "postgres", "version": "19"}}


def _resolve(broken: dict[str, str]) -> baseline.Baseline:
    return baseline.resolve("app", _CURRENT, _TAGS, _HISTORY.get, broken=broken)


def _upgrades(broken: dict[str, str]) -> dict:
    return migration.upgrade_baselines(
        "app",
        "",
        ("compose",),
        (("debian", "amd64"),),
        pin_distro=None,
        pin_architecture=None,
        migration_mode="enabled",
        baselines=lambda *_: _resolve(broken),
    )


def _entry(tag: str, reason: str, **extra) -> dict:
    return {"tag": tag, "reason": reason, "task": "app : step"} | extra


def _problems(document: object, *, central: bool) -> list[str]:
    return markers.marker_problems(
        document,
        source="meta/x",
        central=central,
        known=_TAGS,
        eligible=_TAGS[2:],
        roles=("app",),
    )


class TestResolveSkipsBrokenTags(unittest.TestCase):
    def test_negative_control_without_markers_the_newest_lower_major_wins(self) -> None:
        result = _resolve({})
        self.assertEqual((result.tag, result.skipped), ("v2.1.0", ()))

    def test_a_broken_tag_hands_over_to_the_next_older_eligible_one(self) -> None:
        result = _resolve({"v2.1.0": "pass 1 fails"})
        self.assertEqual(result.tag, "v2.0.0")
        self.assertEqual(result.skipped, (("v2.1.0", "pass 1 fails"),))

    def test_a_broken_tag_without_a_candidate_is_not_reported(self) -> None:
        self.assertEqual(_resolve({"v3.0.0": "irrelevant"}).skipped, ())

    def test_every_candidate_broken_leaves_no_baseline_and_names_why(self) -> None:
        broken = {tag: f"broken {tag}" for tag in _TAGS[:4]}
        result = _resolve(broken)
        self.assertEqual(result.tag, "")
        self.assertEqual(
            result.skipped, tuple((tag, broken[tag]) for tag in reversed(_TAGS[:4]))
        )
        self.assertEqual(len(baseline.render(result).splitlines()), 5)

    def test_a_role_whose_every_candidate_is_broken_draws_no_migration_row(
        self,
    ) -> None:
        self.assertEqual(_upgrades(dict.fromkeys(_TAGS, "x"))["compose"], {})
        self.assertEqual(_upgrades({})["compose"]["amd64"].tag, "v2.1.0")


class TestBrokenFor(unittest.TestCase):
    def setUp(self) -> None:
        self.central = {
            markers.BROKEN_KEY: [
                _entry("v2.1.0", "proxy", scope=markers.SCOPE_ALL),
                _entry("v2.0.0", "redis", scope=["app", "web-app-other"]),
            ]
        }

    def test_central_scope_and_the_role_file_merge(self) -> None:
        own = {markers.BROKEN_KEY: [_entry("v2.1.0", "install")]}
        self.assertEqual(
            markers.broken_for("app", self.central, own),
            {"v2.1.0": "proxy; install", "v2.0.0": "redis"},
        )

    def test_negative_control_a_role_outside_the_scope_list_keeps_the_tag(self) -> None:
        self.assertEqual(
            markers.broken_for("web-app-third", self.central, {}),
            {"v2.1.0": "proxy"},
        )

    def test_both_files_are_read_from_the_tree(self) -> None:
        own = {markers.BROKEN_KEY: [_entry("v1.1.0", "install")]}
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            for path, document in (
                (root / ROLE_FILE_META_MIGRATION, self.central),
                (root / "roles" / "app" / ROLE_FILE_META_MIGRATION, own),
            ):
                dump_yaml(path, document)
            found = markers.broken_baselines("app", root)
            absent = markers.broken_baselines("web-app-none", root)
        self.assertEqual(found, markers.broken_for("app", self.central, own))
        self.assertEqual(absent, {"v2.1.0": "proxy"})


class TestMarkerProblems(unittest.TestCase):
    def test_negative_control_valid_entries_pass(self) -> None:
        for entry, central in (
            (_entry("v2.0.0", "r", scope=["app"]), True),
            (_entry("v2.0.0", "r", scope=markers.SCOPE_ALL), True),
            (_entry("v2.0.0", "r"), False),
        ):
            with self.subTest(entry=entry):
                document = {markers.BROKEN_KEY: [entry]}
                self.assertEqual(_problems(document, central=central), [])

    def test_each_defect_is_reported_once(self) -> None:
        defects = {
            "empty reason": (_entry("v2.0.0", " "), False),
            "missing task": ({"tag": "v2.0.0", "reason": "r"}, False),
            "unknown tag": (_entry("v9.0.0", "r"), False),
            "stale tag": (_entry("v1.0.0", "r"), False),
            "scope in a role file": (_entry("v2.0.0", "r", scope="all"), False),
            "missing scope": (_entry("v2.0.0", "r"), True),
            "unknown scope role": (_entry("v2.0.0", "r", scope=["nope"]), True),
            "empty scope": (_entry("v2.0.0", "r", scope=[]), True),
            "no mapping": ("v2.0.0", False),
        }
        for name, (entry, central) in defects.items():
            with self.subTest(defect=name):
                document = {markers.BROKEN_KEY: [entry]}
                self.assertEqual(len(_problems(document, central=central)), 1)

    def test_a_document_without_the_broken_list_is_refused(self) -> None:
        for document in ({"other": []}, {markers.BROKEN_KEY: "x"}, ["x"]):
            with self.subTest(document=document):
                self.assertEqual(len(_problems(document, central=False)), 1)

    def test_an_absent_file_has_no_problem(self) -> None:
        self.assertEqual(_problems({}, central=True), [])


if __name__ == "__main__":
    unittest.main()
