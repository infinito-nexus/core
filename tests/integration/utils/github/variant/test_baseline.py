from __future__ import annotations

import functools
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.github.variant import baseline, pools
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VARIANTS

_resolve = functools.partial(baseline.resolve, broken={})


def _image(version: str) -> dict:
    return {"db": {"image": "postgres", "version": version}}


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
            mode: _resolve("app", _image("17"), tags, documents.get).tag
            for mode, tags in per_mode.items()
        }
        self.assertEqual(resolved, {"compose": "v101.0.0", "swarm": ""})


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
            architecture: _resolve("app", _image("17"), tags, documents.get).tag
            for architecture, tags in per_architecture.items()
        }
        self.assertEqual(resolved, {"amd64": "v101.0.0", "arm64": ""})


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
        result = _resolve("app", _image("16.4"), per_index[2], documents.get)
        self.assertEqual(result.tag, "v102.0.0")

    def test_negative_control_variant_zero_keeps_the_oldest_release(self) -> None:
        per_index, documents = self._per_index()
        self.assertEqual(per_index[0], ("v101.0.0", "v102.0.0", "v103.0.0"))
        result = _resolve("app", _image("16.4"), per_index[0], documents.get)
        self.assertEqual(result.tag, "v101.0.0")


if __name__ == "__main__":
    unittest.main()
