# covers: meta/categories.yml meta/distros.yml roles/** tests/unit/python/utils/roles/fixtures/gc/any_mode.sh tests/unit/python/utils/roles/fixtures/gc/bounded_exec.sh tests/unit/python/utils/roles/fixtures/gc/no_pressure.sh tests/unit/python/utils/roles/fixtures/gc/unbounded_exec.sh tests/unit/python/utils/roles/fixtures/gc/valid.sh
import shutil
import tempfile
import unittest
from pathlib import Path

from utils.roles.garbage_collector import (
    FILES_WITHOUT_DAYS,
    FILES_WITHOUT_PATHS,
    GARBAGE_COLLECTOR_INSTALLER,
    GARBAGE_COLLECTOR_SCRIPT,
    UNBOUNDED_EXEC,
    garbage_collector_findings,
)
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TASKS_MAIN

FIXTURES = Path(__file__).parent / "fixtures"
VALID_SCRIPT = FIXTURES / "gc" / "valid.sh"
BOUNDED_EXEC_SCRIPT = FIXTURES / "gc" / "bounded_exec.sh"
UNBOUNDED_EXEC_SCRIPT = FIXTURES / "gc" / "unbounded_exec.sh"
ANY_MODE_SCRIPT = FIXTURES / "gc" / "any_mode.sh"
NO_PRESSURE_SCRIPT = FIXTURES / "gc" / "no_pressure.sh"

INSTALLER_TASK = f"""---
- include_tasks: "{{{{ lookup('path_absolute', '{GARBAGE_COLLECTOR_INSTALLER}') }}}}"
"""


class GcFindingsCase:
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.role = Path(self._tmp.name) / "web-app-demo"
        (self.role / ROLE_FILE_META_SERVICES).parent.mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def declare(self, block: str, *, head: str = "") -> None:
        (self.role / ROLE_FILE_META_SERVICES).write_text(
            "---\n" + head + "demo:\n  lifecycle: beta\n" + block
        )

    def ship(self, fixture: Path = VALID_SCRIPT, mode: int = 0o755) -> None:
        script = self.role / GARBAGE_COLLECTOR_SCRIPT
        script.parent.mkdir(parents=True)
        shutil.copyfile(fixture, script)
        script.chmod(mode)

    def register(self) -> None:
        tasks = self.role / ROLE_FILE_TASKS_MAIN
        tasks.parent.mkdir()
        tasks.write_text(INSTALLER_TASK)

    def findings(self, *, required: bool = True) -> list[str]:
        return garbage_collector_findings(self.role, required=required)

    def declare_files(self, *paths: str, days: str = "90") -> None:
        listed = "".join(f'      - "{path}"\n' for path in paths)
        self.declare(
            f"  garbage_collector:\n    type: files\n    days: {days}\n    paths:\n{listed}"
        )


class TestGcDeclarationsThatPass(GcFindingsCase, unittest.TestCase):
    def test_a_nocheck_marker_with_a_reason_passes(self) -> None:
        self.declare(
            "", head="# nocheck: garbage-collector-required  static files only\n"
        )
        self.assertEqual(self.findings(), [])

    def test_native_naming_its_setting_passes(self) -> None:
        self.declare(
            '  garbage_collector:\n    type: native\n    setting: "RETENTION_DAYS"\n'
        )
        self.assertEqual(self.findings(), [])

    def test_a_registered_script_honouring_the_contract_passes(self) -> None:
        self.declare("  garbage_collector:\n    type: script\n")
        self.ship()
        self.register()
        self.assertEqual(self.findings(), [])

    def test_a_container_exec_under_the_in_container_timeout_passes(self) -> None:
        self.declare("  garbage_collector:\n    type: script\n")
        self.ship(BOUNDED_EXEC_SCRIPT)
        self.register()
        self.assertEqual(self.findings(), [])

    def test_registered_files_with_an_age_pass(self) -> None:
        self.declare_files("/data/logs/app.log*", "/sites/{{ site }}/log/web.log*")
        self.register()
        self.assertEqual(self.findings(), [])

    def test_an_optional_role_without_declaration_passes(self) -> None:
        self.declare("")
        self.assertEqual(self.findings(required=False), [])


class TestGcDeclarationsThatFail(GcFindingsCase, unittest.TestCase):
    def test_a_missing_declaration_fails(self) -> None:
        self.declare("")
        self.assertEqual(self.findings(), ["declares no garbage_collector"])

    def test_an_unknown_type_fails(self) -> None:
        self.declare("  garbage_collector:\n    type: sometimes\n")
        self.assertIn("garbage_collector.type must be one of", self.findings()[0])

    def test_the_retired_none_type_fails(self) -> None:
        self.declare('  garbage_collector:\n    type: none\n    reason: "nothing"\n')
        self.assertIn(
            "garbage_collector.type must be one of script, native", self.findings()[0]
        )

    def test_a_bare_nocheck_marker_fails(self) -> None:
        self.declare("", head="# nocheck: garbage-collector-required\n")
        self.assertEqual(
            self.findings(), ["nocheck: garbage-collector-required names no reason"]
        )

    def test_a_declaration_beside_a_nocheck_marker_fails(self) -> None:
        self.declare(
            '  garbage_collector:\n    type: native\n    setting: "RETENTION_DAYS"\n',
            head="# nocheck: garbage-collector-required  static files only\n",
        )
        self.assertEqual(
            self.findings(),
            [
                "declares garbage_collector and carries nocheck: garbage-collector-required"
            ],
        )

    def test_a_nocheck_marker_does_not_excuse_a_shipped_script(self) -> None:
        self.declare(
            "", head="# nocheck: garbage-collector-required  static files only\n"
        )
        self.ship()
        self.assertEqual(
            self.findings(),
            [
                "ships files/shell/garbage_collector.sh but declares no garbage_collector"
            ],
        )

    def test_native_without_a_setting_fails(self) -> None:
        self.declare("  garbage_collector:\n    type: native\n")
        self.assertEqual(
            self.findings(),
            [
                "garbage_collector.type native needs a non-empty garbage_collector.setting"
            ],
        )

    def test_files_without_a_whole_number_of_days_fail(self) -> None:
        self.register()
        for days in ("0", "soon", "true", "1.5"):
            with self.subTest(days=days):
                self.declare_files("/data/logs/app.log*", days=days)
                self.assertEqual(self.findings(), [FILES_WITHOUT_DAYS])

    def test_files_without_a_named_file_fail(self) -> None:
        self.register()
        for path in ("/data/logs/*", "/data/*/app.log", "logs/app.log", "/app.log"):
            with self.subTest(path=path):
                self.declare_files("/data/logs/app.log*", path)
                self.assertEqual(self.findings(), [FILES_WITHOUT_PATHS])

    def test_files_that_no_task_registers_fail(self) -> None:
        self.declare_files("/data/logs/app.log*")
        self.assertEqual(
            self.findings(),
            [
                f"declares garbage_collector.type files but no task includes {GARBAGE_COLLECTOR_INSTALLER}"
            ],
        )

    def test_script_without_a_garbage_collector_script_fails(self) -> None:
        self.declare("  garbage_collector:\n    type: script\n")
        self.register()
        self.assertEqual(
            self.findings(),
            [
                "declares garbage_collector.type script but ships no files/shell/garbage_collector.sh"
            ],
        )

    def test_a_garbage_collector_script_under_another_type_fails(self) -> None:
        self.declare(
            '  garbage_collector:\n    type: native\n    setting: "RETENTION_DAYS"\n'
        )
        self.ship()
        self.assertEqual(
            self.findings(),
            [
                "ships files/shell/garbage_collector.sh but declares garbage_collector.type native"
            ],
        )

    def test_a_garbage_collector_script_without_declaration_fails_even_when_optional(
        self,
    ) -> None:
        self.declare("")
        self.ship()
        self.assertEqual(
            self.findings(required=False),
            [
                "ships files/shell/garbage_collector.sh but declares no garbage_collector"
            ],
        )

    def test_a_script_accepting_any_mode_fails(self) -> None:
        self.declare("  garbage_collector:\n    type: script\n")
        self.ship(ANY_MODE_SCRIPT)
        self.register()
        self.assertEqual(
            self.findings(),
            ["garbage_collector.sh's '*)' branch does not exit non-zero"],
        )

    def test_a_script_missing_the_pressure_mode_fails(self) -> None:
        self.declare("  garbage_collector:\n    type: script\n")
        self.ship(NO_PRESSURE_SCRIPT)
        self.register()
        self.assertEqual(
            self.findings(),
            ["garbage_collector.sh has no case branch for mode 'pressure'"],
        )

    def test_a_script_that_is_not_executable_fails(self) -> None:
        self.declare("  garbage_collector:\n    type: script\n")
        self.ship(mode=0o644)
        self.register()
        self.assertEqual(self.findings(), ["garbage_collector.sh is not executable"])

    def test_a_container_exec_without_the_in_container_timeout_fails(self) -> None:
        self.declare("  garbage_collector:\n    type: script\n")
        self.ship(UNBOUNDED_EXEC_SCRIPT)
        self.register()
        self.assertEqual(self.findings(), [UNBOUNDED_EXEC])

    def test_an_unregistered_script_fails(self) -> None:
        self.declare("  garbage_collector:\n    type: script\n")
        self.ship()
        self.assertEqual(
            self.findings(),
            [
                f"declares garbage_collector.type script but no task includes {GARBAGE_COLLECTOR_INSTALLER}"
            ],
        )


if __name__ == "__main__":
    unittest.main()
