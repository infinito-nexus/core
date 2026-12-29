from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.templating.jinja import render_strict

DIAGNOSE = (
    PROJECT_ROOT / "roles" / "sys-svc-compose" / "files" / "shell" / "diagnose.sh"
)
REDACTOR = (
    PROJECT_ROOT / "roles" / "sys-ctl-hlth-container" / "files" / "python" / "redact.py"
)
LOGGING = PROJECT_ROOT / "group_vars" / "all" / "22_logging.yml"
FIXTURES = Path(__file__).parent / "fixtures" / "diagnose"
WEB = "label=com.docker.swarm.service.name=demo_web"
PLANTED = "Pl4nted-Horse-Battery"


def _rules() -> str:
    logging = load_yaml_any(str(LOGGING))
    return json.dumps(
        {
            "replacement": logging["LOG_REDACTION_REPLACEMENT"],
            "rules": [
                {
                    **rule,
                    "pattern": render_strict(
                        rule["pattern"],
                        variables=logging,
                        var_name=rule["name"],
                        err_prefix="LOG_REDACTION_RULES",
                    ),
                }
                for rule in logging["LOG_REDACTION_RULES"]
            ],
        }
    )


class TestDiagnose(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name)
        self.journal_args = self.bin / "journal-args"
        (self.bin / "container").symlink_to(FIXTURES / "container.sh")
        (self.bin / "journalctl").symlink_to(FIXTURES / "journalctl.sh")

    def _run(self, *args: str, **fake: str) -> subprocess.CompletedProcess:
        """
        Args:
            args: the arguments of the script.
            fake: answers of the stubs and overrides of the environment.
        """
        env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "JOURNAL_LINES": "50",
            "TASK_ROWS": "20",
            "CALL_TIMEOUT": "15",
            "REDACTOR": read_text(str(REDACTOR)),
            "REDACTION_RULES": _rules(),
            "FAKE_FILTER": WEB,
            "FAKE_TASKS": "",
            "FAKE_TASKS_ERROR": "",
            "FAKE_EXITS": "",
            "FAKE_EXITS_ERROR": "",
            "FAKE_IDS": "",
            "FAKE_PS_ERROR": "",
            "FAKE_STATES": "",
            "FAKE_PROBES": "",
            "FAKE_JOURNAL": "",
            "FAKE_JOURNAL_ARGS": str(self.journal_args),
            "FAKE_JOURNAL_RC": "0",
        }
        env.update(fake)
        return subprocess.run(
            ["bash", str(DIAGNOSE), *args],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_task_row_carries_its_node_and_exit_code(self) -> None:
        done = self._run(
            "tasks",
            WEB,
            FAKE_TASKS=(
                "t2|demo_web.1 node=wrk-01 desired=Ready current=Ready error=\n"
                "t1|demo_web.1 node=wrk-02 desired=Shutdown current=Failed error=task: non-zero exit (3)\n"
            ),
            FAKE_EXITS="t2|exit=none message=preparing\nt1|exit=3 message=started\n",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            done.stdout.splitlines(),
            [
                "tasks of demo_web",
                "  demo_web.1 node=wrk-01 desired=Ready current=Ready error= exit=none message=preparing",
                "  demo_web.1 node=wrk-02 desired=Shutdown current=Failed error=task: non-zero exit (3) exit=3 message=started",
            ],
        )

    def test_only_the_newest_task_rows_are_printed(self) -> None:
        done = self._run(
            "tasks",
            WEB,
            TASK_ROWS="1",
            FAKE_TASKS="t2|demo_web.2 newest\nt1|demo_web.1 oldest\n",
        )
        self.assertIn("newest", done.stdout)
        self.assertNotIn("oldest", done.stdout)

    def test_a_service_without_a_task_says_so(self) -> None:
        done = self._run("tasks", WEB)
        self.assertIn("swarm holds no task of it", done.stdout)

    def test_unreadable_tasks_are_reported_instead_of_hidden(self) -> None:
        done = self._run("tasks", WEB, FAKE_TASKS_ERROR="no such service")
        self.assertEqual(done.returncode, 0)
        self.assertIn("the tasks are not readable: no such service", done.stdout)

    def test_unreadable_exit_codes_keep_the_task_rows(self) -> None:
        done = self._run(
            "tasks",
            WEB,
            FAKE_TASKS="t1|demo_web.1 current=Failed\n",
            FAKE_EXITS_ERROR="daemon busy",
        )
        self.assertIn("the exit codes are not readable: daemon busy", done.stdout)
        self.assertIn("demo_web.1 current=Failed", done.stdout)

    def test_a_compose_container_has_no_swarm_task(self) -> None:
        done = self._run("tasks", "id=c1", FAKE_TASKS="t1|stray\n")
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_a_container_prints_its_state_and_its_journal(self) -> None:
        done = self._run(
            "containers",
            WEB,
            FAKE_IDS="c2\nc1\n",
            FAKE_STATES="/demo_web.1.t2 state=running\n/demo_web.1.t1 state=exited exit=3\n",
            FAKE_JOURNAL="first line\nsecond line\n",
        )
        self.assertEqual(
            done.stdout.splitlines(),
            [
                f"containers with {WEB}",
                "  /demo_web.1.t2 state=running",
                "  /demo_web.1.t1 state=exited exit=3",
                "last 50 journal lines",
                "  first line",
                "  second line",
            ],
        )
        asked = read_text(str(self.journal_args)).splitlines()
        self.assertIn("--lines=50", asked)
        self.assertEqual(asked[-2:], ["CONTAINER_ID_FULL=c2", "CONTAINER_ID_FULL=c1"])

    def test_a_failing_health_probe_is_printed(self) -> None:
        done = self._run(
            "containers",
            WEB,
            FAKE_IDS="c1\n",
            FAKE_STATES="/demo_web state=running health=unhealthy\n",
            FAKE_PROBES="failed health probe exit=1: connection refused\n",
        )
        self.assertIn("failed health probe exit=1: connection refused", done.stdout)

    def test_a_node_without_a_container_prints_nothing(self) -> None:
        done = self._run("containers", WEB)
        self.assertEqual((done.returncode, done.stdout), (0, ""))
        self.assertFalse(self.journal_args.exists())

    def test_a_failing_container_engine_is_reported(self) -> None:
        done = self._run("containers", WEB, FAKE_PS_ERROR="daemon is down")
        self.assertIn("are not readable: daemon is down", done.stdout)

    def test_an_empty_and_an_unreadable_journal_are_told_apart(self) -> None:
        empty = self._run("containers", WEB, FAKE_IDS="c1\n")
        self.assertIn("the journal holds no line of them", empty.stdout)
        unreadable = self._run(
            "containers",
            WEB,
            FAKE_IDS="c1\n",
            FAKE_JOURNAL="No journal files were opened",
            FAKE_JOURNAL_RC="1",
        )
        self.assertIn(
            "the journal is not readable: No journal files were opened",
            unreadable.stdout,
        )

    def test_a_planted_password_never_reaches_the_output(self) -> None:
        coloured = f"DB_PASSWORD\x1b[0m\x1b[36m=\x1b[1;32m{PLANTED}\x1b[0m\n"
        sources = {
            "FAKE_JOURNAL": f"DB_PASSWORD={PLANTED}\n",
            "FAKE_JOURNAL coloured": coloured,
            "FAKE_JOURNAL reset": f"DB_PASSWORD\x1b(B\x1b[m={PLANTED}\n",
            "FAKE_JOURNAL colons": f"DB_PASSWORD\x1b[38:5:1m={PLANTED}\n",
            "FAKE_JOURNAL link": f"DB_PASSWORD\x1b]8;;http://a/\x1b\\={PLANTED}\n",
            "FAKE_JOURNAL title": f"DB_PASSWORD\x1b]0;app\x07={PLANTED}\n",
            "FAKE_JOURNAL one byte": f"DB_PASSWORD\x9b31m={PLANTED}\n",
            "FAKE_JOURNAL unseen": f"DB_PASSWORD\u200b\ufeff\u2060={PLANTED}\n",
            "FAKE_JOURNAL soft": f"DB_PASS\u00ad\ufe0f\u061cWORD={PLANTED}\n",
            "FAKE_JOURNAL control": f"DB_PASS\x1b[0\x01mWORD={PLANTED}\n",
            "FAKE_JOURNAL nested": f"DB_PASS\x1b\x1b[31m[31mWORD={PLANTED}\n",
            "FAKE_JOURNAL url": f"postgres://app:{PLANTED}@database/app\n",
            "FAKE_STATES": f"/demo_web error=exec: app --password={PLANTED}\n",
            "FAKE_PROBES": f"failed health probe exit=1: Authorization: Bearer {PLANTED}\n",
        }
        for source, text in sources.items():
            with self.subTest(source=source):
                done = self._run(
                    "containers", WEB, FAKE_IDS="c1\n", **{source.split()[0]: text}
                )
                self.assertNotIn(PLANTED, done.stdout + done.stderr)
                self.assertIn("[REDACTED]", done.stdout)

    def test_a_log_line_cannot_pose_as_a_line_of_the_report(self) -> None:
        done = self._run(
            "containers",
            WEB,
            FAKE_IDS="c1\n",
            FAKE_JOURNAL="a\x85node n2\u2028node n3\u2029node n4\rnode n5\n",
        )
        self.assertIn("  anode n2node n3node n4node n5\n", done.stdout)

    def test_letters_beside_a_terminal_sequence_stay(self) -> None:
        done = self._run(
            "containers",
            WEB,
            FAKE_IDS="c1\n",
            FAKE_JOURNAL="größer \x1b[31mals\x1b[0m »100 €« [ok]\n",
        )
        self.assertIn("  größer als »100 €« [ok]\n", done.stdout)

    def test_a_password_in_a_task_error_never_reaches_the_output(self) -> None:
        done = self._run(
            "tasks",
            WEB,
            FAKE_TASKS=f"t1|demo_web.1 error=exec: app --password={PLANTED}\n",
        )
        self.assertNotIn(PLANTED, done.stdout + done.stderr)
        self.assertIn("[REDACTED]", done.stdout)

    def test_a_failing_redaction_withholds_every_line(self) -> None:
        broken = {
            "rules": json.dumps({"replacement": "x", "rules": [{"name": "broken"}]}),
            "program": "raise SystemExit(1)",
        }
        for case, override in (
            ("rules", {"REDACTION_RULES": broken["rules"]}),
            ("program", {"REDACTOR": broken["program"]}),
        ):
            with self.subTest(broken=case):
                done = self._run(
                    "containers",
                    WEB,
                    FAKE_IDS="c1\n",
                    FAKE_JOURNAL=f"plain words around {PLANTED}\n",
                    **override,
                )
                self.assertEqual(done.returncode, 1)
                self.assertEqual(
                    done.stdout,
                    "withheld, because the redaction failed on this node\n",
                )
                self.assertNotIn(PLANTED, done.stderr)

    def test_an_unknown_report_is_refused(self) -> None:
        done = self._run("volumes", WEB)
        self.assertEqual(done.returncode, 64)
        self.assertIn("usage:", done.stderr)


if __name__ == "__main__":
    unittest.main()
