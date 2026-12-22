from __future__ import annotations

import unittest

from jinja2 import Template

from tests.utils.ansible_assert import holds
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "sys-svc-journalctl"
CAP_FILE = ROLE / "tasks" / "utils" / "retention_cap.yml"
CAP = load_yaml_any(str(CAP_FILE))[0]
JOURNAL = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["svc-journalctl"]
AI = load_yaml_any(str(PROJECT_ROOT / "group_vars" / "all" / "16_ai.yml"))
AUDIT = AI["AI_AUDIT_RETENTION_SEC"]
CALLERS = ("svc-ai-mcp-adapter", "svc-ai-agent-broker")


def _admits(retention: object, archive: object) -> bool:
    settings = {"max_retention_sec": retention, "max_file_sec": archive}

    def lookup(kind: str, *terms: str) -> object:
        if kind != "config" or terms[0] != "sys-svc-journalctl":
            raise AssertionError(f"unexpected lookup {kind} {terms}")
        return settings[terms[1].rsplit(".", 1)[1]]

    return holds(
        CAP,
        {
            "lookup": lookup,
            "journal_retention_cap_sec": str(AUDIT),
            "journal_retention_subject": "records",
        },
    )


def _include(role: str) -> dict:
    tasks = load_yaml_any(str(PROJECT_ROOT / "roles" / role / "tasks" / "00_core.yml"))
    lookup = {"lookup": lambda _kind, path: str(PROJECT_ROOT / path)}
    return next(
        task
        for task in tasks
        if "include_tasks" in task
        and Template(str(task["include_tasks"]), autoescape=True).render(lookup)
        == str(CAP_FILE)
    )


class TestRetentionCap(unittest.TestCase):
    def test_the_shipped_journal_is_admitted(self):
        self.assertTrue(_admits(JOURNAL["max_retention_sec"], JOURNAL["max_file_sec"]))

    def test_a_journal_that_outlives_the_cap_by_its_archive_interval_is_refused(
        self,
    ):
        archive = JOURNAL["max_file_sec"]
        self.assertTrue(_admits(str(AUDIT - archive), str(archive)))
        self.assertFalse(_admits(str(AUDIT - archive + 1), str(archive)))
        self.assertFalse(_admits(str(AUDIT), str(archive)))

    def test_a_disabled_or_unit_suffixed_setting_is_refused(self):
        archive = JOURNAL["max_file_sec"]
        retention = JOURNAL["max_retention_sec"]
        for kept, interval in (
            ("0", archive),
            (retention, "0"),
            ("2month", archive),
            (retention, "1day"),
            ("-1", archive),
        ):
            with self.subTest(kept=kept, interval=interval):
                self.assertFalse(_admits(str(kept), str(interval)))

    def test_every_ai_role_caps_its_log_lines_at_the_audit_retention(self):
        for role in CALLERS:
            with self.subTest(role):
                cap = _include(role)["vars"]["journal_retention_cap_sec"]
                self.assertEqual(
                    int(
                        Template(cap, autoescape=True).render(
                            AI_AUDIT_RETENTION_SEC=AUDIT
                        )
                    ),
                    AUDIT,
                )
