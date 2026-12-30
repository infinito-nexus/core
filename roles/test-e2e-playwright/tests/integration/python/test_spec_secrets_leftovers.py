from __future__ import annotations

import importlib
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from . import ROLE
from ._spec_secrets_process import fakes

_unit = "roles.test-e2e-playwright.tests.unit.python"
trust = importlib.import_module(f"{_unit}.test_spec_secrets_trust")
leftovers = importlib.import_module(f"{_unit}.test_spec_secrets_leftovers")
wiring = importlib.import_module(f"{_unit}._spec_secrets_wiring")
reruns = importlib.import_module(
    "roles.test-e2e-playwright.tests.integration.python.test_spec_secrets_rerun"
)

CA_MODE = fakes.CA_MODE
edited = fakes.edited
scratch_text = fakes.scratch_text
OWN_UID = trust.OWN_UID
WORDS_TAKEN = trust.WORDS_TAKEN
ca_argv = trust.ca_argv
ca_files = trust.ca_files
EXTRA_PROXY = leftovers.EXTRA_PROXY
files_below = leftovers.files_below
environment = wiring.environment
render = wiring.render
role_tasks = wiring.role_tasks
role_vars = wiring.role_vars
RERUN = reruns.RERUN
rerun = reruns.rerun

ARCHIVE = ROLE / "files" / "archive_playwright_reports.sh"
ARCHIVED = re.compile(r"^for item in (.+); do$", re.MULTILINE)
CLEARED = re.compile(r'^rm -rf -- ("\$reports_dir/[^"]+" ?)+$', re.MULTILINE)
SLOT_WIPE = ('rm -rf "${subdir:?}"\n', "")
RERUN_CLEAR = (
    (
        'rm -rf -- "$reports_dir/playwright-junit.xml" "$reports_dir/playwright-report"'
        ' "$reports_dir/test-results" "$reports_dir/run-parallel"\n'
    ),
    "",
)
RERUN_CA = ('\t"${ca_args[@]}"\n', "")
CA_REFUSALS = {
    "link": "is a link or no regular file",
    "mode": "is neither root's nor yours",
    "words": "takes only .ca-trust",
}
EXTRA_HOST = ("--add-host", "evil.example:host-gateway")
LINK_TAKEN = ('[[ -L "$ca_trust" || (-e "$ca_trust" && ! -f "$ca_trust") ]]', "false")
MODE_TAKEN = (
    '[[ ("$ca_owner" == 0 || "$ca_owner" == "$EUID") && $((ca_mode & ~0644)) == 0 ]]',
    "true",
)
STALE = (
    "run-parallel/result.json",
    "run-parallel/stdout",
    "test-results/old.png",
    "playwright-report/index.html",
)
ATTEMPT_ONE = (
    "variant-0/initial/playwright-junit.xml",
    "variant-0/initial/run-parallel/result.json",
    "variant-1/initial/playwright-junit.xml",
)
CA_FILE = "🔐 List the CA trust words"
RUN_PASS = "03_run_pass.yml"
PASS_CLEAR = "🧹 Remove the outputs an earlier run left unarchived"
EARLIER = "earlier run"


def archived(*replacements: tuple[str, str]) -> dict[str, str]:
    """Archive a retry's junit into the slot its first attempt filled.

    Args:
        *replacements: changes to the archive script, for a negative control.

    Returns:
        The text of each file below the reports dir afterwards, by path.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        script, reports = root / ARCHIVE.name, root / "reports"
        script.write_text(edited(ARCHIVE, *replacements), encoding="utf-8")
        for path in (*ATTEMPT_ONE, "playwright-junit.xml"):
            (reports / path).parent.mkdir(parents=True, exist_ok=True)
            (reports / path).write_text("retry" if "/" not in path else "attempt 1")
        subprocess.run(
            ["bash", str(script), str(reports), "0", "false"],
            capture_output=True,
            check=True,
        )
        return {path: scratch_text(reports / path) for path in files_below(reports)}


def cleared_outputs(rerun_text: str, archive_text: str) -> list[str]:
    """Compare what a rerun clears before it runs with what the archive moves.

    Args:
        rerun_text: the text of ``rerun-spec.sh``.
        archive_text: the text of ``archive_playwright_reports.sh``.

    Returns:
        One message when the rerun clears no top-level output or other ones
        than the archive keeps per slot.
    """
    moved = ARCHIVED.search(archive_text)
    cleared = CLEARED.search(rerun_text)
    if not moved or not cleared:
        return ["the rerun or the archive names no top-level outputs"]
    names = re.findall(r'"\$reports_dir/([^"]+)"', cleared.group(0))
    if sorted(names) != sorted(moved.group(1).split()):
        return [f"the rerun clears {sorted(names)}, the archive moves others"]
    return []


def pass_cleared(run_pass: list[dict], reports: Path) -> list[Path]:
    """List what a deploy pass removes before its serial run and its queued job.

    Args:
        run_pass: the parsed ``03_run_pass.yml``.
        reports: the pass reports dir the removals are rendered for.

    Returns:
        Each path an ``absent`` file task before the run removes, from the
        tasks no ``when`` skips.
    """
    first_run = next(i for i, t in enumerate(run_pass) if t["name"].startswith("🏃"))
    cleared = []
    for task in run_pass[:first_run]:
        made = task.get("ansible.builtin.file") or {}
        if made.get("state") != "absent" or "when" in task:
            continue
        loop_var = task.get("loop_control", {}).get("loop_var", "item")
        items = render(
            str(task["loop"]),
            _playwright_pass_reports_dir=str(reports),
            TEST_E2E_PLAYWRIGHT_LAST_FAILED_FILE=role_vars()[
                "TEST_E2E_PLAYWRIGHT_LAST_FAILED_FILE"
            ],
        )
        cleared += [
            Path(render(str(made["path"]), **{loop_var: item})) for item in items
        ]
    return cleared


def adopted(run_pass: list[dict]) -> dict[str, str]:
    """Archive a deploy pass that wrote no report where an earlier run left its outputs.

    Args:
        run_pass: the parsed ``03_run_pass.yml``, whose removals run first.

    Returns:
        The text of each file below the reports dir afterwards, by path.
    """
    with tempfile.TemporaryDirectory() as tmp:
        reports = Path(tmp) / "reports"
        for path in (*ATTEMPT_ONE, *STALE, "playwright-junit.xml"):
            (reports / path).parent.mkdir(parents=True, exist_ok=True)
            (reports / path).write_text(EARLIER)
        for path in pass_cleared(run_pass, reports):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        subprocess.run(
            ["bash", str(ARCHIVE), str(reports), "0", "false"],
            capture_output=True,
            check=True,
        )
        return {path: scratch_text(reports / path) for path in files_below(reports)}


def rerun_ca(
    *replacements: tuple[str, str], extra=(), mode: int, linked=False, masker=()
) -> tuple[int, bool, list[str]]:
    """Rerun a role with the template after a deploy under ``self_signed``.

    Args:
        *replacements: changes to ``rerun-spec.sh``, for a negative control.
        extra: words the stage ``.ca-trust`` holds after the deploy's.
        mode: the mode of the stage ``.ca-trust``.
        linked: whether the stage ``.ca-trust`` is a link to its words.
        masker: changes to the container check, for a negative control.

    Returns:
        The exit code, whether the run carried the deploy's CA trust words
        in one piece, and which of ``CA_REFUSALS`` the script printed.
    """
    with tempfile.TemporaryDirectory() as tmp:
        words = ca_argv(ca_files(Path(tmp), CA_MODE))
        found = rerun(
            (),
            *replacements,
            run_code=0,
            ca="".join(f"{w}\n" for w in (*words, *extra)),
            ca_mode=mode,
            ca_linked=linked,
            masker=(OWN_UID, *masker),
        )
        run = found["run"]
        whole = any(run[at : at + len(words)] == words for at in range(len(run)))
        said = [name for name, text in CA_REFUSALS.items() if text in found["said"]]
        return found["rc"], whole, said


def ca_file_words(words: list[str]) -> list[str]:
    """Render the stage ``.ca-trust`` the deploy writes for a run with spec secrets.

    Args:
        words: the ``_playwright_ca_argv`` of the setup.

    Returns:
        Its non-empty lines, each one word.
    """
    task = importlib.import_module(_unit).role_task("03_run_pass.yml", CA_FILE)
    content = environment().from_string(task["ansible.builtin.copy"]["content"])
    rendered = content.render(_playwright_ca_argv=words, _playwright_ca_required=True)
    return [line for line in rendered.splitlines() if line]


class TestSpecSecretsLeftovers(unittest.TestCase):
    def test_a_retry_replaces_its_whole_slot_and_keeps_the_others(self) -> None:
        self.assertEqual(
            archived(),
            {
                "variant-0/initial/playwright-junit.xml": "retry",
                "variant-1/initial/playwright-junit.xml": "attempt 1",
            },
        )

    def test_a_rerun_clears_the_outputs_the_archive_moves_before_it_runs(
        self,
    ) -> None:
        texts = (read_text(str(RERUN)), read_text(str(ARCHIVE)))
        self.assertEqual(cleared_outputs(*texts), [])
        found = rerun((), stale=STALE, run_code=0, ca_mode=CA_MODE)
        self.assertEqual([found["rc"], found["kept"]], [0, []])

    def test_a_deploy_pass_archives_no_output_an_earlier_run_left(self) -> None:
        self.assertEqual(adopted(role_tasks(RUN_PASS)), {ATTEMPT_ONE[2]: EARLIER})

    def test_a_rerun_carries_the_deploys_ca_trust_words(self) -> None:
        self.assertEqual(rerun_ca(mode=CA_MODE), (0, True, []))
        with tempfile.TemporaryDirectory() as tmp:
            words = ca_argv(ca_files(Path(tmp), CA_MODE))
        self.assertEqual(ca_file_words(words), words)

    def test_a_rerun_refuses_a_ca_trust_file_it_cannot_trust(self) -> None:
        for extra in (EXTRA_HOST, EXTRA_PROXY):
            with self.subTest(extra=extra):
                found = rerun_ca(extra=extra, mode=CA_MODE)
                self.assertEqual(found, (70, False, ["words"]))
        self.assertEqual(rerun_ca(mode=0o666), (2, False, ["mode"]))
        self.assertEqual(rerun_ca(linked=True, mode=CA_MODE), (2, False, ["link"]))


class TestSpecSecretsLeftoversNegativeControls(unittest.TestCase):
    def test_an_archive_that_keeps_the_first_attempts_leftovers_is_caught(
        self,
    ) -> None:
        self.assertIn("variant-0/initial/run-parallel/result.json", archived(SLOT_WIPE))

    def test_a_rerun_that_keeps_its_earlier_outputs_is_caught(self) -> None:
        text = edited(RERUN, RERUN_CLEAR)
        self.assertNotEqual(cleared_outputs(text, read_text(str(ARCHIVE))), [])
        found = rerun((), RERUN_CLEAR, stale=STALE, run_code=0, ca_mode=CA_MODE)
        self.assertEqual(found["kept"], list(STALE))

    def test_a_deploy_pass_that_keeps_an_earlier_runs_outputs_is_caught(
        self,
    ) -> None:
        run_pass = role_tasks(RUN_PASS)
        kept = [task for task in run_pass if not task["name"].startswith(PASS_CLEAR)]
        self.assertEqual(len(kept), len(run_pass) - 1)
        self.assertEqual(adopted(kept)[ATTEMPT_ONE[0]], EARLIER)

    def test_a_rerun_without_the_ca_trust_words_is_caught(self) -> None:
        self.assertEqual(rerun_ca(RERUN_CA, mode=CA_MODE), (70, False, ["words"]))

    def test_a_rerun_that_trusts_any_ca_trust_file_is_caught(self) -> None:
        loose = rerun_ca(extra=EXTRA_PROXY, mode=CA_MODE, masker=(WORDS_TAKEN,))
        self.assertEqual(loose, (0, True, []))
        self.assertEqual(rerun_ca(MODE_TAKEN, mode=0o666), (0, True, []))
        linked = rerun_ca(LINK_TAKEN, linked=True, mode=CA_MODE)
        self.assertNotIn("link", linked[2])


if __name__ == "__main__":
    unittest.main()
