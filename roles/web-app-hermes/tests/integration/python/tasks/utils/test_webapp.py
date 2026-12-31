# covers: roles/web-app-hermes/** roles/web-app-hermes/tests/integration/*/** utils/**
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-hermes"
TASKS = ROLE / "tasks/utils/webapp.yml"
VARIABLES = ROLE / ROLE_FILE_VARS_MAIN
FOUND = "3 pre-gateway chat(s) to adopt (3 cli)."
CLOSED = "Skipped 1: launch_credentials_unavailable (its saved model route is gone)."
NOTHING = "Nothing to adopt: every local chat belongs to its gateway."
OLDER = [FOUND, "Dry run: nothing was adopted."]
COPY = "state-snapshots/20261224-120000-before-adoption"
COPIED = "State snapshot created: 20261224-120000-before-adoption"
LOST = "  ⚠ CRITICAL: could not snapshot DB file(s): state.db"


def _tasks() -> dict:
    """Returns: the tasks that register a result, by the name they register, each
    with all conditions it runs under, the one of its block first.
    """
    found = {}
    for entry in DataLoader().load_from_file(str(TASKS), trusted_as_template=True):
        outer = [entry["when"]] if "block" in entry else []
        for task in entry.get("block", [entry]):
            if "register" in task:
                inner = [task["when"]] if "when" in task else []
                found[task["register"]] = task | {"when": outer + inner}
    return found


def _result(output: list[str], code: int = 0) -> dict:
    return {"rc": code, "stdout": "\n".join(output), "stdout_lines": output}


def judged(output: list[str], code: int = 0) -> dict:
    """Args:
        output: lines `hermes sessions adopt` prints.
        code: its exit code.

    Returns:
        Whether the deploy tries again, reports a change, and which chats it names.
    """
    tasks = DataLoader().load_from_file(str(TASKS), trusted_as_template=True)
    adopt = next(
        task for task in tasks if task.get("register") == "hermes_sessions_adopt"
    )
    report = tasks[tasks.index(adopt) + 1]
    templar = Templar(
        loader=DataLoader(),
        variables={"hermes_sessions_adopt": _result(output, code)},
    )
    return {
        "again": not templar.evaluate_conditional(adopt["until"]),
        "changed": templar.evaluate_conditional(adopt["changed_when"]),
        "named": templar.template(report["ansible.builtin.debug"]["msg"])
        if templar.evaluate_conditional(report["when"])
        else [],
    }


def held(files: list[str]) -> list[str]:
    """Args:
        files: files an earlier deploy left on the volume.

    Returns:
        The lines the deploy reads when it looks for a copy on that volume.
    """
    argv = _tasks()["hermes_adoption_copy"]["ansible.builtin.command"]["argv"]
    label = load_yaml_any(str(VARIABLES))["HERMES_ADOPTION_COPY_LABEL"]
    templar = Templar(
        loader=DataLoader(), variables={"HERMES_ADOPTION_COPY_LABEL": label}
    )
    search = [templar.template(word) for word in argv[argv.index("find") + 2 :]]
    with tempfile.TemporaryDirectory() as volume:
        for name in files:
            file = Path(volume, name)
            file.parent.mkdir(parents=True)
            file.touch()
        return subprocess.run(
            ["find", volume, *search], capture_output=True, check=True, text=True
        ).stdout.splitlines()


def copies(older: list[str], found: list[str]) -> bool:
    """Args:
        older: lines the dry run of the adoption prints.
        found: lines the search for an earlier copy prints.

    Returns:
        Whether the deploy copies the chats before the adoption.
    """
    tasks = _tasks()
    variables = {"hermes_sessions_older": _result(older)}
    looking = Templar(loader=DataLoader(), variables=variables)
    asked = all(
        looking.evaluate_conditional(condition)
        for condition in tasks["hermes_adoption_copy"]["when"]
    )
    variables["hermes_adoption_copy"] = _result(found) if asked else {"skipped": True}
    templar = Templar(loader=DataLoader(), variables=variables)
    return all(
        templar.evaluate_conditional(condition)
        for condition in tasks["hermes_adoption_copied"]["when"]
    )


def stops(output: list[str], code: int = 0) -> bool:
    """Args:
        output: lines `hermes backup --quick` prints.
        code: its exit code.

    Returns:
        Whether the deploy stops before the adoption.
    """
    return Templar(
        loader=DataLoader(),
        variables={"hermes_adoption_copied": _result(output, code)},
    ).evaluate_conditional(_tasks()["hermes_adoption_copied"]["failed_when"])


class TestAdoption(unittest.TestCase):
    def test_a_first_deploy_reports_the_adopted_chats(self) -> None:
        self.assertEqual(
            {"again": False, "changed": True, "named": []},
            judged([FOUND, "Adopted 3 chat(s)."]),
        )

    def test_a_second_deploy_changes_nothing(self) -> None:
        self.assertEqual(
            {"again": False, "changed": False, "named": []}, judged([NOTHING])
        )

    def test_a_chat_that_cannot_go_on_is_named_and_is_no_change(self) -> None:
        self.assertEqual(
            {"again": False, "changed": False, "named": [CLOSED]},
            judged([FOUND, "Adopted 0 chat(s).", CLOSED]),
        )

    def test_a_gateway_that_is_not_ready_is_asked_again(self) -> None:
        self.assertTrue(judged([], code=1)["again"])


class TestCopy(unittest.TestCase):
    def test_older_chats_are_copied_once(self) -> None:
        self.assertTrue(copies(OLDER, held([])))
        self.assertFalse(copies(OLDER, held([f"{COPY}/state.db"])))

    def test_a_copy_without_the_chats_is_made_again(self) -> None:
        for left in (
            f"{COPY}/config.yaml",
            f"{COPY}.partial/state.db",
            f"profiles/work/{COPY}/state.db",
        ):
            with self.subTest(left=left):
                self.assertTrue(copies(OLDER, held([left])))

    def test_without_older_chats_nothing_is_copied(self) -> None:
        self.assertFalse(copies([NOTHING], []))

    def test_no_adoption_follows_a_copy_that_misses_the_chats(self) -> None:
        self.assertFalse(stops([COPIED]))
        for output, code in (
            ([LOST, COPIED], 0),
            (["No state files found to snapshot."], 0),
            ([], 1),
        ):
            with self.subTest(output=output, code=code):
                self.assertTrue(stops(output, code))


if __name__ == "__main__":
    unittest.main()
