from __future__ import annotations

import functools
import os
import re
import unittest

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "test-e2e-playwright"
RERUN = PROJECT_ROOT / "scripts" / "tests" / "e2e" / "rerun-spec.sh"
ISOLATED = re.compile(r"""python3[\s'",-]+I[\s'",-]+B\b""")
TRAP = re.compile(r"^\ttrap '(.*)' (HUP|INT|TERM)(?: +# nocheck: .*)?$", re.MULTILINE)
LAUNCH = '-- "$@" &\nmasker_pid=$!\nwait "$masker_pid"\n'
UNFORWARDED_TERM = ('kill -TERM "$masker_pid"', "true")
UNKEPT_PID = (LAUNCH, '-- "$@" &\nwait "$!"\n')


def unforwarded(script: str) -> list[str]:
    """Name the signals the rerun's traps keep from the masker until the run ends.

    Args:
        script: the text of ``rerun-spec.sh``.

    Returns:
        Each of HUP, INT and TERM whose trap sends no such signal to the
        masker's pid before it waits, then ``launch`` when that pid is not
        kept right after the masker starts.
    """
    traps = {name: body for body, name in TRAP.findall(script)}
    missing = [
        name
        for name in ("HUP", "INT", "TERM")
        if f'kill -{name} "$masker_pid"'
        not in traps.get(name, "").partition("; wait;")[0]
    ]
    return missing if LAUNCH in script else [*missing, "launch"]


@functools.cache
def helper_texts() -> dict[str, str]:
    """Read every file that starts a helper of the role with ``python3``.

    Returns:
        The text of each role task file, of ``vars/main.yml`` and of
        ``rerun-spec.sh`` by path, scanned once; copy it before changing it.
    """
    tasks = str(ROLE / "tasks") + os.sep
    paths = [
        path
        for path in iter_project_files(extensions=(".yml",))
        if path.startswith(tasks)
    ]
    paths += [str(ROLE / ROLE_FILE_VARS_MAIN), str(RERUN)]
    return {path: read_text(path) for path in sorted(paths)}


def unisolated(texts: dict[str, str]) -> list[str]:
    """Name the files that start ``python3`` without ``-I -B``.

    Args:
        texts: file text by path.

    Returns:
        The paths where a ``python3`` lacks the two flags right behind it.
    """
    return [
        path
        for path, text in texts.items()
        if text.count("python3") != len(ISOLATED.findall(text))
    ]


class TestSpecSecretsShared(unittest.TestCase):
    def test_every_helper_starts_isolated_without_bytecode(self) -> None:  # nocheck: test.text-presence -- policy lint over every task, vars and rerun file that starts python3; negative control below  # fmt: skip
        self.assertEqual(unisolated(helper_texts()), [])

    def test_the_rerun_hands_each_cancel_signal_to_the_masker(self) -> None:  # nocheck: test.text-presence -- parses every trap statement of rerun-spec.sh per signal; negative control below  # fmt: skip
        self.assertEqual(unforwarded(read_text(str(RERUN))), [])


class TestSpecSecretsSharedNegativeControls(unittest.TestCase):
    def test_a_helper_started_without_isolation_is_caught(self) -> None:
        texts = dict(helper_texts())
        vars_main = str(ROLE / ROLE_FILE_VARS_MAIN)
        texts[vars_main] = texts[vars_main].replace("'-I', ", "", 1)
        self.assertEqual(unisolated(texts), [vars_main])

    def test_a_rerun_that_keeps_a_signal_or_the_pid_from_the_masker_is_caught(self) -> None:  # nocheck: test.text-presence -- negative control of the trap parser on mutated scripts  # fmt: skip
        script = read_text(str(RERUN))
        for change, expected in (
            (UNFORWARDED_TERM, ["TERM"]),
            (UNKEPT_PID, ["launch"]),
        ):
            with self.subTest(old=change[0]):
                self.assertEqual(script.count(change[0]), 1)
                self.assertEqual(unforwarded(script.replace(*change)), expected)


if __name__ == "__main__":
    unittest.main()
