from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from difflib import ndiff
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.github.variant.baseline import BASELINE_FLOOR
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VARIANTS

from ._migration_helpers import (
    COMPAT,
    checkout_fixups,
    patched_compat,
    placed,
    reread,
    stages_here,
)

PINNED = {
    "web-app-discourse": ("discourse", "ref"),
    "web-app-mediawiki": ("mediawiki", "version"),
}


RUNNER = Path("roles/web-app-matrix/files/flavor/ansible/runner/Dockerfile")
REQUIREMENTS = PROJECT_ROOT / "requirements" / "requirements.git.yml"
RELEASES = (BASELINE_FLOOR, "v17.0.0")
FILTERING = "community.library_inventory_filtering_v1"
BRIDGE_VARS = Path("roles/web-app-matrix/templates/flavor/ansible/vars.yml.j2")
BRIDGE_PIN = Path("roles/web-app-matrix/meta/addons/mautrix-meta.yml")
BRIDGE_VERSION = "matrix_bridge_mautrix_meta_instagram_version"
MATOMO_LOCK = Path("roles/web-app-matomo/files/shell/first_start.sh")


def _services(root: Path, role: str) -> Path:
    return root / "roles" / role / ROLE_FILE_META_SERVICES


def _released(ref: str, path: Path) -> str | None:
    """Args:
        ref: the release tag to read from.
        path: the file to read, relative to the repository root.

    Returns:
        the file at that release, or None when the tag is not fetched.
    """
    shown = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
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


def _fixup(
    raw: str, relative: Path, text: str, compat: Path
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Args:
        raw: the scratch directory the baseline checkout lands in.
        relative: the file of the baseline, relative to its root.
        text: what that file holds.
        compat: the compat.sh to run.

    Returns:
        the finished checkout fixups and the file after them.
    """
    root = Path(raw) / "checkout"
    root.mkdir()
    stages_here(root)
    target = placed(root, relative, text)
    return checkout_fixups(root, compat), reread(target)


def _requested(image: str) -> list[str]:
    """Args:
        image: the text of a runner image.

    Returns:
        the arguments its RUN line hands to ansible-galaxy collection install.
    """
    joined = image.replace("\\\n", " ")
    found = re.search(
        r"^RUN ansible-galaxy collection install (.*)$", joined, re.MULTILINE
    )
    if found is None:
        raise AssertionError("the image installs no collection")
    return found.group(1).split()


def _from_git(names: list[str]) -> set[str]:
    return {
        f"git+{entry['source']},{entry['version']}"
        for entry in load_yaml(str(REQUIREMENTS))["collections"]
        if entry["name"] in names
    }


class TestBaselinePinsFixed(unittest.TestCase):
    def _floor(self) -> dict[str, str]:
        texts = {
            role: _released(BASELINE_FLOOR, _services(Path(), role)) for role in PINNED
        }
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


def _release(ref: str, path: Path) -> str:
    """Args:
        ref: the release tag to read from.
        path: the file to read, relative to the repository root.

    Returns:
        the file at that release; the test is skipped without the tag.
    """
    text = _released(ref, path)
    if text is None:
        raise unittest.SkipTest(f"{ref} is not fetched")
    return text


class TestBaselineCollectionsFromGit(unittest.TestCase):
    def test_every_release_fetches_its_collections_from_git(self) -> None:
        for ref in RELEASES:
            with self.subTest(ref=ref), tempfile.TemporaryDirectory() as raw:
                before = _release(ref, RUNNER)
                result, after = _fixup(raw, RUNNER, before, COMPAT)
                self.assertEqual(result.returncode, 0, result.stderr)
                names = [*_requested(before), FILTERING]
                self.assertEqual(set(_requested(after)), _from_git(names))
                self.assertEqual(len(_requested(after)), len(names))

    def test_a_baseline_that_installs_from_a_file_stays_as_released(self) -> None:
        here = read_text(str(PROJECT_ROOT / RUNNER))
        with tempfile.TemporaryDirectory() as raw:
            result, after = _fixup(raw, RUNNER, here, COMPAT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(after, here)

    def test_a_collection_without_a_git_source_fails_the_fixup_loudly(self) -> None:
        unknown = "RUN ansible-galaxy collection install \\\n      acme.unknown\n"
        with tempfile.TemporaryDirectory() as raw:
            result, after = _fixup(raw, RUNNER, unknown, COMPAT)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("has no git source", result.stderr)
        self.assertEqual(after, unknown)

    def test_negative_control_without_the_fixup_galaxy_is_asked(self) -> None:
        source = read_text(str(COMPAT))
        dropped = source.replace("\tbaseline-collections-from-git\n", "")
        self.assertNotEqual(dropped, source)
        before = _release(BASELINE_FLOOR, RUNNER)
        with tempfile.TemporaryDirectory() as raw:
            _empty, compat = patched_compat(raw, dropped)
            result, after = _fixup(raw, RUNNER, before, compat)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse([name for name in _requested(after) if "git+" in name])


class TestBaselineInstagramBridge(unittest.TestCase):
    def _added(self, compat: Path, raw: str) -> list[str]:
        """Args:
            compat: the compat.sh to run.
            raw: the scratch directory the baseline checkout lands in.

        Returns:
            the lines the fixups add to the playbook variables of v17.0.0.
        """
        before = _release("v17.0.0", BRIDGE_VARS)
        result, after = _fixup(raw, BRIDGE_VARS, before, compat)
        self.assertEqual(result.returncode, 0, result.stderr)
        changes = list(ndiff(before.splitlines(), after.splitlines()))
        self.assertFalse([line for line in changes if line.startswith("- ")])
        return [line[2:] for line in changes if line.startswith("+ ")]

    def test_the_release_pulls_the_bridge_this_tree_pulls(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            (added,) = self._added(COMPAT, raw)
        pinned = load_yaml(str(PROJECT_ROOT / BRIDGE_PIN))["version"]
        self.assertEqual(load_yaml_str(added), {BRIDGE_VERSION: pinned})

    def test_a_baseline_without_the_gap_stays_as_released(self) -> None:
        here = read_text(str(PROJECT_ROOT / BRIDGE_VARS))
        for before in (here, _release(BASELINE_FLOOR, BRIDGE_VARS)):
            with self.subTest(), tempfile.TemporaryDirectory() as raw:
                result, after = _fixup(raw, BRIDGE_VARS, before, COMPAT)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(after, before)

    def test_a_bridge_without_a_version_fails_the_fixup_loudly(self) -> None:
        before = _release("v17.0.0", BRIDGE_VARS)
        with tempfile.TemporaryDirectory() as raw:
            tree = Path(raw) / "tree"
            placed(tree, BRIDGE_PIN, "enabled: false\n")
            compat = placed(
                tree, COMPAT.relative_to(PROJECT_ROOT), read_text(str(COMPAT))
            )
            result, after = _fixup(raw, BRIDGE_VARS, before, compat)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no version in", result.stderr)
        self.assertEqual(after, before)

    def test_negative_control_without_the_fixup_no_version_is_set(self) -> None:
        source = read_text(str(COMPAT))
        dropped = source.replace("\tbaseline-instagram-bridge\n", "")
        self.assertNotEqual(dropped, source)
        with tempfile.TemporaryDirectory() as raw:
            _empty, compat = patched_compat(raw, dropped)
            self.assertEqual(self._added(compat, raw), [])


class TestBaselineMatomoAlone(unittest.TestCase):
    SERVICES = _services(Path(), "web-app-matomo")

    def test_every_release_fills_its_volume_from_one_matomo(self) -> None:
        for ref in RELEASES:
            with self.subTest(ref=ref), tempfile.TemporaryDirectory() as raw:
                before = _release(ref, self.SERVICES)
                result, after = _fixup(raw, self.SERVICES, before, COMPAT)
                self.assertEqual(result.returncode, 0, result.stderr)
                expected = load_yaml_str(before)
                expected["matomo"]["replicas"] = 1
                self.assertEqual(load_yaml_str(after), expected)

    def test_a_baseline_whose_first_start_locks_stays_as_released(self) -> None:
        here = read_text(str(PROJECT_ROOT / self.SERVICES))
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "checkout"
            stages_here(root)
            placed(root, MATOMO_LOCK, "")
            services = placed(root, self.SERVICES, here)
            result = checkout_fixups(root, COMPAT)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(reread(services), here)

    def test_negative_control_without_the_fixup_every_node_starts_one(self) -> None:
        source = read_text(str(COMPAT))
        dropped = source.replace("\tbaseline-matomo-alone\n", "")
        self.assertNotEqual(dropped, source)
        before = _release("v17.0.0", self.SERVICES)
        with tempfile.TemporaryDirectory() as raw:
            _empty, compat = patched_compat(raw, dropped)
            _result, after = _fixup(raw, self.SERVICES, before, compat)
        self.assertEqual(after, before)


class TestBaselineWeblateApart(unittest.TestCase):
    VARIANTS = Path("roles/web-svc-translate") / ROLE_FILE_META_VARIANTS

    def test_only_the_first_variant_of_the_release_leaves_weblate_out(self) -> None:
        before = _release("v17.0.0", self.VARIANTS)
        with tempfile.TemporaryDirectory() as raw:
            result, after = _fixup(raw, self.VARIANTS, before, COMPAT)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = load_yaml_str(before)
        here = load_yaml_str(read_text(str(PROJECT_ROOT / self.VARIANTS)))
        self.assertNotEqual(
            expected[0]["services"]["weblate"], here[0]["services"]["weblate"]
        )
        expected[0]["services"]["weblate"] = here[0]["services"]["weblate"]
        self.assertEqual(load_yaml_str(after), expected)

    def test_a_baseline_that_leaves_it_out_stays_as_released(self) -> None:
        here = read_text(str(PROJECT_ROOT / self.VARIANTS))
        with tempfile.TemporaryDirectory() as raw:
            result, after = _fixup(raw, self.VARIANTS, here, COMPAT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(after, here)

    def test_a_baseline_without_the_variants_passes(self) -> None:
        self.assertIsNone(_released(BASELINE_FLOOR, self.VARIANTS))
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "checkout"
            root.mkdir()
            stages_here(root)
            result = checkout_fixups(root, COMPAT)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((root / self.VARIANTS).exists())

    def test_negative_control_without_the_fixup_weblate_stays(self) -> None:
        source = read_text(str(COMPAT))
        dropped = source.replace("\tbaseline-weblate-apart\n", "")
        self.assertNotEqual(dropped, source)
        before = _release("v17.0.0", self.VARIANTS)
        with tempfile.TemporaryDirectory() as raw:
            _empty, compat = patched_compat(raw, dropped)
            _result, after = _fixup(raw, self.VARIANTS, before, compat)
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
