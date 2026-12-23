from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from ._spec_secrets_process import MASKER, fakes, install
from .test_spec_secrets_rerun import CIDFILE, rerun

CA_MODE = fakes.CA_MODE
QUICK = fakes.QUICK
SEARCH_PATH = "sys.path.append(str(Path(__file__).parent))\n"
SHADOW = (
    "import pathlib\n"
    "pathlib.Path(__file__).with_name('shadowed').touch()\n"
    "raise ImportError('planted')\n"
)
RM_CHECK = 'if ! rm -rf -- "$secrets_dir"; then'
RM_BLOCK = (
    f"\t\t{RM_CHECK}\n"
    '\t\t\techo "spec secrets: $secrets_dir could not be removed whole, remove it as its owner" >&2\n'
    "\t\t\t((status)) || status=1\n"
    "\t\tfi\n"
)
FAILING_RM = (RM_CHECK, "if ! false; then")
UNREMOVED = "could not be removed whole"
RUN_CODE = 3
REFUSED = 70
NAME_ARG = ' ${masker_pid:+"$run_name"}'
SCRUB_CHECK = (
    '\t\tif ! python3 -I -B "$masker" scrub "$secrets_dir" "$reports_dir"'
    f" docker{NAME_ARG}; then\n"
)
UNCHECKED_SCRUB = (
    SCRUB_CHECK,
    SCRUB_CHECK.replace("if ! ", "").replace("; then", "\n\t\tif false; then"),
)
SPLIT = '\tpython3 -I -B "$spec_secrets" split "$secrets_dir"\n'
UNWRITTEN_CID = (CIDFILE, '--cidfile "$secrets_dir/.cid" ')
UNSTARTED = (SPLIT, f"{SPLIT}\tfalse\n")
UNSTARTED_SAID = re.compile(
    r"spec secrets files written: 1\n"
    r"spec secrets: publishing the reports failed: [^\n]+\n"
    r"spec secrets: the scrub failed, [^\n]+ may hold only part of the reports,"
    r" all of them masked\n"
)
RUN_NAME = re.compile(r"infinito-playwright-rerun-\d+")
UNPROVEN = re.compile(rf"container {RUN_NAME.pattern} may still run")
REMOVAL_BOUND = 2 * float(QUICK[1].rpartition(" ")[2])


def masker_start(*replacements: tuple[str, str], planted: bool = False) -> list:
    """Start the installed masker isolated, a stdlib module planted next to it.

    Args:
        *replacements: changes to the masker, for a negative control.
        planted: whether a ``json.py`` that marks its import sits in its dir.

    Returns:
        The exit code of a bad-usage call, whether its helpers were not
        found, whether the planted module ran and whether bytecode was
        written.
    """
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        install(bin_dir, Path(tmp), *replacements)
        if planted:
            (bin_dir / "json.py").write_text(SHADOW, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(bin_dir / MASKER.name), "usage"],
            capture_output=True,
            text=True,
            check=False,
            cwd=tmp,
        )
        return [
            result.returncode,
            "ModuleNotFoundError" in result.stderr,
            (bin_dir / "shadowed").exists(),
            (bin_dir / "__pycache__").exists(),
        ]


class TestSpecSecretsShared(unittest.TestCase):
    def test_the_isolated_masker_finds_its_helpers_but_no_planted_module(
        self,
    ) -> None:
        self.assertEqual(masker_start(), [2, False, False, False])
        self.assertEqual(masker_start(planted=True), [2, False, False, False])

    def test_a_rerun_whose_run_dir_cannot_be_removed_keeps_its_status(self) -> None:
        found = rerun((), FAILING_RM, run_code=RUN_CODE, ca_mode=CA_MODE)
        self.assertEqual(found["rc"], RUN_CODE)
        self.assertIn(UNREMOVED, found["said"])

    def test_a_rerun_removes_its_container_by_name_within_the_removal_bound(
        self,
    ) -> None:
        started = time.monotonic()
        found = rerun((), UNWRITTEN_CID, stuck=True, run_code=0, ca_mode=CA_MODE)
        self.assertLess(time.monotonic() - started, REMOVAL_BOUND)
        self.assertTrue(found["ran"])
        self.assertEqual([found["rc"], found["left"]], [1, []])
        self.assertTrue(found["removed"])
        self.assertTrue(all(map(RUN_NAME.fullmatch, found["removed"])))
        self.assertRegex(found["said"], UNPROVEN)

    def test_a_rerun_that_ends_before_its_masker_starts_names_no_container(
        self,
    ) -> None:
        found = rerun((), UNSTARTED, stuck=True, run_code=0, ca_mode=CA_MODE)
        self.assertEqual([found["rc"], found["removed"], found["left"]], [1, [], []])
        said = found["said"].splitlines(keepends=True)
        spoken = "".join(line for line in said if line.startswith("spec secrets"))
        self.assertIsNotNone(UNSTARTED_SAID.fullmatch(spoken), spoken)


class TestSpecSecretsSharedNegativeControls(unittest.TestCase):
    def test_a_masker_that_misses_or_shadows_its_search_path_is_caught(
        self,
    ) -> None:
        self.assertEqual(masker_start((SEARCH_PATH, ""))[:2], [1, True])
        front = SEARCH_PATH.replace("append(", "insert(0, ")
        self.assertEqual(masker_start((SEARCH_PATH, front), planted=True)[2], True)

    def test_a_rerun_whose_removal_failure_ends_the_trap_or_its_status_is_caught(
        self,
    ) -> None:
        unchecked = (RM_BLOCK, "\t\tfalse\n")
        found = rerun((), unchecked, run_code=RUN_CODE, ca_mode=CA_MODE)
        self.assertNotIn(UNREMOVED, found["said"])
        self.assertEqual(found["rc"], 1)
        overwriting = (RM_BLOCK, RM_BLOCK.replace("((status)) || status=1", "status=1"))
        found = rerun((), overwriting, FAILING_RM, run_code=RUN_CODE, ca_mode=CA_MODE)
        self.assertEqual(found["rc"], 1)

    def test_a_rerun_that_hands_the_scrub_no_name_is_caught(self) -> None:
        nameless = ((CIDFILE, ""), (NAME_ARG, ""))
        found = rerun((), *nameless, stuck=True, run_code=0, ca_mode=CA_MODE)
        self.assertEqual([found["rc"], found["removed"]], [REFUSED, []])
        self.assertNotRegex(found["said"], UNPROVEN)

    def test_a_rerun_whose_failed_scrub_ends_the_trap_is_caught(self) -> None:
        unchecked = ((CIDFILE, ""), UNCHECKED_SCRUB)
        found = rerun((), *unchecked, stuck=True, run_code=0, ca_mode=CA_MODE)
        self.assertEqual(found["rc"], 1)
        self.assertNotEqual(found["left"], [])

    def test_a_rerun_that_names_a_container_its_masker_never_started_is_caught(
        self,
    ) -> None:
        eager = (UNSTARTED, (NAME_ARG, ' "$run_name"'))
        found = rerun((), *eager, stuck=True, run_code=0, ca_mode=CA_MODE)
        self.assertTrue(found["removed"])
        self.assertRegex(found["said"], UNPROVEN)


if __name__ == "__main__":
    unittest.main()
