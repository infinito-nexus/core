from __future__ import annotations

import contextlib
import io
import os
import stat
import tempfile
import unittest
from pathlib import Path

from tests.utils.unprivileged import unprivileged

from ._spec_secrets_fakes import RAW, VALUE, leaks, load_masker, scratch_text

FRAGMENT = "\N{LATIN SMALL LETTER E WITH ACUTE} \U0001f600 "
NAME_CHECK = "if named(str(Path(here, name)), masks):"
COPIED_MODE = (
    "swap(into, name, PUBLISHED_FILE, copy)",
    "swap(into, name, stat.S_IMODE(os.fstat(handle.fileno()).st_mode), copy)",
)
INHERITED_DIR_MODE = (
    "        os.fchmod(descriptor, PUBLISHED_DIR)\n",
    "        pass\n",
)


def published_names(module) -> tuple[int, list[str]]:
    """Publish staged reports, two of whose paths hold a piece of the value.

    Args:
        module: the loaded masker.

    Returns:
        The number ``publish`` refused and the names in the reports dir.
    """
    with tempfile.TemporaryDirectory() as tmp:
        staged, reports = Path(tmp) / "staged", Path(tmp) / "reports"
        (staged / VALUE[-20:]).mkdir(parents=True)
        (staged / VALUE[-20:] / "report.xml").write_text("ok")
        (staged / f"{VALUE[19:38]}.png").write_text("ok")
        (staged / "playwright-junit.xml").write_text("ok")
        refused = module.publish(staged, reports, module.windows([RAW]))
        return refused, sorted(os.listdir(reports))


def published_modes(module) -> dict[str, int]:
    """Publish a setuid and a setgid report from a setgid, sticky directory.

    Args:
        module: the loaded masker.

    Returns:
        The mode bits of each published path by its name below the reports
        dir, which ``publish`` creates in a setgid parent, ``.`` included.
    """
    with tempfile.TemporaryDirectory() as tmp:
        staged, reports = Path(tmp) / "staged", Path(tmp) / "setgid" / "reports"
        reports.parent.mkdir()
        reports.parent.chmod(0o2777)
        (staged / "sub").mkdir(parents=True)
        for path, mode in (
            (staged / "top.xml", 0o4755),
            (staged / "sub" / "a.png", 0o2777),
        ):
            path.write_text("ok")
            path.chmod(mode)
        (staged / "sub").chmod(0o3777)
        module.publish(staged, reports, module.windows([RAW]))
        return {
            name: stat.S_IMODE((reports / name).lstat().st_mode)
            for name in (".", "top.xml", "sub", "sub/a.png")
        }


class TestSpecSecretsMasking(unittest.TestCase):
    @unprivileged
    def test_a_report_that_cannot_be_rewritten_fails_the_scrub(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_masker()
            locked = Path(tmp) / "locked"
            locked.mkdir()
            (locked / "report.xml").write_text(VALUE)
            locked.chmod(0o555)
            try:
                self.assertEqual(module.scrub(Path(tmp), module.windows([RAW])), 1)
            finally:
                locked.chmod(0o755)

    def test_a_directory_swapped_for_a_link_mid_walk_is_never_followed(self) -> None:
        module = load_masker()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "reports" / "sub").mkdir(parents=True)
            (root / "reports" / "sub" / "report.xml").write_text(VALUE)
            (root / "outside").mkdir()
            (root / "outside" / "report.xml").write_text(VALUE)
            walk = module.walk

            def swapping(directory, failed):
                for item in walk(directory, failed):
                    (root / "reports" / "sub").rename(root / "reports" / "old")
                    (root / "reports" / "sub").symlink_to(root / "outside")
                    yield item

            module.walk = swapping
            self.assertEqual(module.scrub(root / "reports", module.windows([RAW])), 0)
            self.assertEqual(scratch_text(root / "outside" / "report.xml"), VALUE)
            self.assertFalse(
                leaks(scratch_text(root / "reports" / "old" / "report.xml"), VALUE)
            )

    def test_a_report_whose_path_holds_a_value_is_never_published(self) -> None:
        self.assertEqual(published_names(load_masker()), (2, ["playwright-junit.xml"]))

    def test_reports_are_published_with_fixed_modes_whatever_the_container_set(
        self,
    ) -> None:
        self.assertEqual(
            published_modes(load_masker()),
            {".": 0o755, "top.xml": 0o644, "sub": 0o755, "sub/a.png": 0o644},
        )

    def test_the_leak_check_counts_bytes_not_characters(self) -> None:
        self.assertTrue(leaks(f"<{FRAGMENT}>", VALUE))

    def test_bad_usage_and_a_foreign_run_directory_are_refused(self) -> None:
        module = load_masker()
        with tempfile.TemporaryDirectory() as tmp:
            for argv, code in (
                (["scrub", tmp], 2),
                (["scrub", tmp, tmp], 2),
                (["scrub", tmp, tmp, "docker", "name", "extra"], 2),
                (["mask", tmp, tmp, "true"], 2),
                (["mask", tmp, tmp, "--", "true"], 2),
                (["baseline", tmp], 2),
                (["scrub", tmp, tmp, "docker"], 1),
                (["scrub", tmp, tmp, "docker", "name"], 1),
                (["mask", tmp, tmp, "--", "true", "--"], 70),
            ):
                with self.subTest(argv=argv):
                    with contextlib.redirect_stderr(io.StringIO()):
                        returned = module.main(["spec_secrets_mask.py", *argv])
                    self.assertEqual(returned, code)


class TestSpecSecretsMaskingNegativeControls(unittest.TestCase):
    def test_a_publish_that_copies_a_name_holding_a_value_is_caught(self) -> None:
        self.assertEqual(
            published_names(load_masker((NAME_CHECK, "if False:"))),
            (0, sorted(["playwright-junit.xml", VALUE[-20:], f"{VALUE[19:38]}.png"])),
        )

    def test_a_publish_that_copies_the_container_modes_is_caught(self) -> None:
        self.assertEqual(published_modes(load_masker(COPIED_MODE))["top.xml"], 0o4755)

    def test_a_publish_whose_directories_keep_a_setgid_parent_bit_is_caught(
        self,
    ) -> None:
        modes = published_modes(load_masker(INHERITED_DIR_MODE))
        self.assertTrue(modes["."] & modes["sub"] & stat.S_ISGID)

    def test_a_masker_that_walks_a_linked_reports_dir_is_caught(self) -> None:
        module = load_masker(
            (
                "        return os.open(root, spec_secrets.OPEN_DIR)",
                "        return os.open(root, os.O_RDONLY)",
            )
        )
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "target").mkdir()
            (Path(tmp) / "target" / "report.xml").write_text(VALUE)
            (Path(tmp) / "reports").symlink_to(Path(tmp) / "target")
            self.assertEqual(
                module.scrub(Path(tmp) / "reports", module.windows([RAW])), 0
            )
            self.assertFalse(
                leaks(scratch_text(Path(tmp) / "target" / "report.xml"), VALUE)
            )


if __name__ == "__main__":
    unittest.main()
