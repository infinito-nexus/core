from __future__ import annotations

import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.github.variant import baseline, pools
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VARIANTS

_TAGS = ("v1.0.0", "v1.1.0", "v2.0.0", "v2.1.0", "v3.0.0")


def _image(version: str, name: str = "postgres") -> dict:
    return {"db": {"image": name, "version": version}}


def _reader(history: dict[str, dict | None]):
    return history.get


class TestMajor(unittest.TestCase):
    def test_reads_the_leading_number_of_a_semver_or_a_suffixed_tag(self) -> None:
        self.assertEqual(baseline.major("v3.0.39"), 3)
        self.assertEqual(baseline.major("33-fpm-alpine"), 33)
        self.assertEqual(baseline.major("19"), 19)

    def test_rejects_words_dates_digests_and_shas(self) -> None:
        for version in (
            "latest",
            "stable-11031",
            "2026.11",
            "sha256:0123abcd",
            "34b32f99a727c47b679adde33f4702a001e02979",
        ):
            with self.subTest(version=version):
                self.assertIsNone(baseline.major(version))


class TestDependencies(unittest.TestCase):
    def test_finds_images_and_repositories_at_any_depth(self) -> None:
        found = baseline.dependencies(
            {
                "app": {"image": "nextcloud", "version": "33"},
                "tool": {
                    "repository": "https://example.org/x.git",
                    "ref": "v1.0.0",
                    "nested": {"image": "redis", "version": "7"},
                },
                "bond": {"enabled": True},
            }
        )
        self.assertEqual(sorted(found), ["app", "tool", "tool.nested"])
        self.assertEqual(found["tool"].name, "https://example.org/x.git")

    def test_an_image_without_a_version_is_no_dependency(self) -> None:
        self.assertEqual(baseline.dependencies({"app": {"image": "nextcloud"}}), {})


class TestResolve(unittest.TestCase):
    def test_a_multi_major_jump_takes_the_newest_tag_below_the_current_major(
        self,
    ) -> None:
        history = {
            "v1.0.0": _image("16"),
            "v1.1.0": _image("16"),
            "v2.0.0": _image("17"),
            "v2.1.0": _image("17"),
            "v3.0.0": _image("19"),
        }
        result = baseline.resolve("svc-db", _image("19"), _TAGS, _reader(history))
        self.assertEqual(result.tag, "v2.1.0")
        self.assertEqual(
            [(s.baseline, s.current) for s in result.selections], [("17", "19")]
        )

    def test_the_oldest_candidate_across_dependencies_wins(self) -> None:
        def doc(pg: str, redis: str) -> dict:
            return {
                "db": {"image": "postgres", "version": pg},
                "cache": {"image": "redis", "version": redis},
            }

        history = {
            "v1.0.0": doc("16", "6"),
            "v1.1.0": doc("17", "6"),
            "v2.0.0": doc("17", "7"),
            "v2.1.0": doc("17", "7"),
            "v3.0.0": doc("18", "7"),
        }
        result = baseline.resolve("app", doc("18", "7"), _TAGS, _reader(history))
        self.assertEqual(result.tag, "v1.1.0")
        self.assertEqual(
            {s.dependency: s.tag for s in result.selections},
            {"cache": "v1.1.0", "db": "v2.1.0"},
        )

    def test_versions_without_a_major_and_unchanged_versions_are_ignored(
        self,
    ) -> None:
        history = {tag: _image("latest") for tag in _TAGS}
        self.assertEqual(
            baseline.resolve("app", _image("latest"), _TAGS, _reader(history)).tag, ""
        )
        for old, new in (("17.4", "17.4"), ("17.4-alpine", "17.4.0-alpine")):
            with self.subTest(old=old, new=new):
                history = {tag: _image(old) for tag in _TAGS}
                self.assertEqual(
                    baseline.resolve("app", _image(new), _TAGS, _reader(history)).tag,
                    "",
                )

    def test_without_a_lower_major_the_oldest_lower_version_is_the_origin(
        self,
    ) -> None:
        for old, middle, new in (
            ("15.6", "15.7", "15.8"),
            ("15.6-alpine", "15.7-alpine", "15.8-alpine"),
            ("v2.3.0", "v2.3.1", "v2.4.1"),
        ):
            with self.subTest(new=new):
                history = {
                    "v1.0.0": _image(old),
                    "v1.1.0": _image(old),
                    "v2.0.0": _image(middle),
                    "v2.1.0": _image(new),
                    "v3.0.0": _image(new),
                }
                result = baseline.resolve("app", _image(new), _TAGS, _reader(history))
                self.assertEqual(result.tag, "v1.0.0")
                (selection,) = result.selections
                self.assertEqual(
                    (selection.rule, selection.origin, selection.current),
                    (baseline.SAME_MAJOR, old, new),
                )

    def test_a_lower_major_still_wins_over_a_lower_version(self) -> None:
        history = {
            "v1.0.0": _image("14.9"),
            "v1.1.0": _image("15.1"),
            "v2.0.0": _image("15.6"),
            "v2.1.0": _image("15.8"),
            "v3.0.0": _image("15.8"),
        }
        result = baseline.resolve("app", _image("15.8"), _TAGS, _reader(history))
        self.assertEqual(result.tag, "v1.0.0")
        self.assertEqual(
            [(s.rule, s.baseline) for s in result.selections],
            [(baseline.LOWER_MAJOR, "14.9")],
        )

    def test_the_fallback_competes_with_other_dependencies_for_the_oldest_tag(
        self,
    ) -> None:
        def doc(pg: str, redis: str) -> dict:
            return {
                "db": {"image": "postgres", "version": pg},
                "cache": {"image": "redis", "version": redis},
            }

        history = {
            "v1.0.0": doc("16", "7.0"),
            "v1.1.0": doc("16", "7.2"),
            "v2.0.0": doc("17", "7.2"),
            "v2.1.0": doc("17", "7.2"),
            "v3.0.0": doc("17", "7.4"),
        }
        result = baseline.resolve("app", doc("17", "7.4"), _TAGS, _reader(history))
        self.assertEqual(result.tag, "v1.0.0")
        self.assertEqual(
            {s.dependency: (s.tag, s.origin) for s in result.selections},
            {"cache": ("v1.0.0", "7.0"), "db": ("v1.1.0", "16")},
        )

    def test_a_version_that_cannot_be_ordered_is_no_candidate(self) -> None:
        for old, new in (("15.beta", "15.8"), ("15.6", "15.8rc1")):
            with self.subTest(old=old, new=new):
                history = {tag: _image(old) for tag in _TAGS}
                self.assertEqual(
                    baseline.resolve("app", _image(new), _TAGS, _reader(history)).tag,
                    "",
                )

    def test_the_origin_is_the_version_in_the_role_tag(self) -> None:
        def doc(pg: str, redis: str) -> dict:
            return {
                "db": {"image": "postgres", "version": pg},
                "cache": {"image": "redis", "version": redis},
            }

        history = {
            "v1.0.0": doc("15", "6"),
            "v1.1.0": doc("16", "6"),
            "v2.0.0": doc("16", "7"),
            "v2.1.0": doc("17", "7"),
            "v3.0.0": doc("18", "7"),
        }
        result = baseline.resolve("app", doc("18", "7"), _TAGS, _reader(history))
        self.assertEqual(result.tag, "v1.1.0")
        self.assertEqual(
            baseline.parse_versions(baseline.versions(result)),
            [("redis", "6", "7"), ("postgres", "16", "18")],
        )

    def test_a_renamed_image_is_not_compared_across_names(self) -> None:
        history = {tag: _image("10", name="mysql") for tag in _TAGS}
        result = baseline.resolve("app", _image("11", "mariadb"), _TAGS, history.get)
        self.assertEqual(result.tag, "")

    def test_no_baseline_once_the_role_is_absent_from_a_tag(self) -> None:
        history = {
            "v1.0.0": _image("16"),
            "v1.1.0": None,
            "v2.0.0": _image("19"),
            "v2.1.0": _image("19"),
            "v3.0.0": _image("19"),
        }
        result = baseline.resolve("app", _image("19"), _TAGS, _reader(history))
        self.assertEqual(result.tag, "")
        self.assertIn("no baseline", baseline.render(result))

    def test_tags_that_are_no_release_are_skipped(self) -> None:
        history = {"latest": _image("1"), "v1.0.0": _image("2")}
        result = baseline.resolve(
            "app", _image("3"), ("latest", "v1.0.0"), _reader(history)
        )
        self.assertEqual(result.tag, "v1.0.0")


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        env={
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.org",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.org",
            "PATH": "/usr/bin:/bin",
            "HOME": str(cwd),
        },
    )


class TestServicesInTags(unittest.TestCase):
    def test_reads_each_tag_and_marks_a_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _git(root, "init", "-q")
            (root / "README").write_text("x\n")
            _git(root, "add", "README")
            _git(root, "commit", "-q", "-m", "a")
            _git(root, "tag", "v101.0.0")
            services = root / "roles" / "app" / ROLE_FILE_META_SERVICES
            services.parent.mkdir(parents=True)
            services.write_text("db:\n  image: postgres\n  version: '17'\n")
            _git(root, "add", "roles")
            _git(root, "commit", "-q", "-m", "b")
            _git(root, "tag", "v102.0.0")
            documents = baseline.services_in_tags("app", ("v102.0.0", "v101.0.0"), root)
            self.assertEqual(baseline.release_tags(root), ("v101.0.0", "v102.0.0"))
        self.assertEqual(
            documents["v102.0.0"], {"db": {"image": "postgres", "version": "17"}}
        )
        self.assertIsNone(documents["v101.0.0"])


def _floor() -> tuple[int, ...]:
    return tuple(
        int(part)
        for part in baseline.RELEASE_TAG.match(baseline.BASELINE_FLOOR).groups()
    )


def _above_floor(minor: int) -> str:
    major, floor_minor, patch = _floor()
    return f"v{major}.{floor_minor + minor}.{patch}"


class TestReleaseTags(unittest.TestCase):
    def setUp(self) -> None:
        self.tags = (
            "v9.0.0",
            f"v{_floor()[0] - 1}.99.99",
            _above_floor(0),
            _above_floor(10),
        )

    def _listed(self) -> tuple[str, ...]:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _git(root, "init", "-q")
            for minor, tag in enumerate(self.tags):
                _release(root, tag, f"17.{minor}", ())
            return baseline.release_tags(root)

    def test_no_release_older_than_the_floor_is_listed(self) -> None:
        self.assertEqual(set(self._listed()), set(self.tags[2:]))

    def test_negative_control_without_the_floor_every_release_is_listed(
        self,
    ) -> None:
        with unittest.mock.patch.object(baseline, "BASELINE_FLOOR", "v0.0.0"):
            self.assertEqual(set(self._listed()), set(self.tags))


def _release(
    root: Path,
    tag: str,
    version: str,
    entries: tuple[str, ...],
    variants: int = 0,
) -> None:
    services = root / "roles" / "app" / ROLE_FILE_META_SERVICES
    services.parent.mkdir(parents=True, exist_ok=True)
    services.write_text(f"db:\n  image: postgres\n  version: '{version}'\n")
    if variants:
        (root / "roles" / "app" / ROLE_FILE_META_VARIANTS).write_text(
            "- {}\n" * variants
        )
    for entry in entries:
        (root / entry).parent.mkdir(parents=True, exist_ok=True)
        (root / entry).write_text("x\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", tag)
    _git(root, "tag", tag)


class TestModeTags(unittest.TestCase):
    def test_a_mode_only_takes_releases_whose_tooling_can_deploy_it(self) -> None:
        compose = baseline.PASS_ONE_ENTRIES["compose"]
        swarm = baseline.PASS_ONE_ENTRIES["swarm"]
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _git(root, "init", "-q")
            _release(root, "v101.0.0", "16", (compose,))
            _release(root, "v102.0.0", "17", (compose, swarm))
            per_mode = {
                mode: baseline.mode_tags(mode, root) for mode in ("compose", "swarm")
            }
            documents = baseline.services_in_tags("app", ("v101.0.0", "v102.0.0"), root)
        self.assertEqual(
            per_mode, {"compose": ("v101.0.0", "v102.0.0"), "swarm": ("v102.0.0",)}
        )
        resolved = {
            mode: baseline.resolve("app", _image("17"), tags, documents.get).tag
            for mode, tags in per_mode.items()
        }
        self.assertEqual(resolved, {"compose": "v101.0.0", "swarm": ""})

    def test_every_deploy_mode_names_its_pass_one_entry(self) -> None:
        self.assertEqual(set(baseline.PASS_ONE_ENTRIES), set(pools.MODES))


class TestArchitectureTags(unittest.TestCase):
    def test_an_architecture_only_takes_releases_whose_ci_deployed_on_it(
        self,
    ) -> None:
        arm64 = baseline.ARCHITECTURE_ENTRIES["arm64"]
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _git(root, "init", "-q")
            _release(root, "v101.0.0", "16", ())
            _release(root, "v102.0.0", "17", (arm64,))
            per_architecture = {
                architecture: baseline.architecture_tags(architecture, root)
                for architecture in pools.ARCHITECTURES
            }
            documents = baseline.services_in_tags("app", ("v101.0.0", "v102.0.0"), root)
        self.assertEqual(
            per_architecture,
            {"amd64": ("v101.0.0", "v102.0.0"), "arm64": ("v102.0.0",)},
        )
        resolved = {
            architecture: baseline.resolve("app", _image("17"), tags, documents.get).tag
            for architecture, tags in per_architecture.items()
        }
        self.assertEqual(resolved, {"amd64": "v101.0.0", "arm64": ""})

    def test_every_architecture_entry_is_a_known_architecture_the_tree_carries(
        self,
    ) -> None:
        for architecture, entry in baseline.ARCHITECTURE_ENTRIES.items():
            with self.subTest(architecture=architecture):
                self.assertIn(architecture, pools.ARCHITECTURES)
                self.assertTrue((baseline.PROJECT_ROOT / entry).is_file())


class TestVariantTags(unittest.TestCase):
    def _per_index(self) -> tuple[dict[int, tuple[str, ...]], dict]:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            _git(root, "init", "-q")
            _release(root, "v101.0.0", "16.1", ())
            _release(root, "v102.0.0", "16.2", (), variants=3)
            _release(root, "v103.0.0", "16.3", (), variants=3)
            per_index = {
                index: baseline.variant_tags("app", index, root) for index in (0, 2)
            }
            documents = baseline.services_in_tags(
                "app", ("v101.0.0", "v102.0.0", "v103.0.0"), root
            )
        return per_index, documents

    def test_a_release_lacking_the_row_variant_is_no_candidate(self) -> None:
        per_index, documents = self._per_index()
        self.assertEqual(per_index[2], ("v102.0.0", "v103.0.0"))
        result = baseline.resolve("app", _image("16.4"), per_index[2], documents.get)
        self.assertEqual(result.tag, "v102.0.0")

    def test_negative_control_variant_zero_keeps_the_oldest_release(self) -> None:
        per_index, documents = self._per_index()
        self.assertEqual(per_index[0], ("v101.0.0", "v102.0.0", "v103.0.0"))
        result = baseline.resolve("app", _image("16.4"), per_index[0], documents.get)
        self.assertEqual(result.tag, "v101.0.0")


if __name__ == "__main__":
    unittest.main()
