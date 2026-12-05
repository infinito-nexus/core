from __future__ import annotations

import unittest
from pathlib import Path

import yaml

from tests.utils.ansible_assert import assert_task, holds

ROOT = Path(__file__).resolve().parents[5]
ROLE = ROOT / "roles" / "svc-ai-mcp-adapter"
CAP = assert_task(
    ROLE / "tasks" / "00_core.yml",
    "🛑 Refuse a journal that keeps the audit records longer than 30 days",
)
VARS = yaml.safe_load((ROLE / "vars" / "main.yml").read_text())
AUDIT = VARS["MCP_ADAPTER_AUDIT_RETENTION_SEC"]
ARCHIVE = VARS["MCP_ADAPTER_JOURNAL_ARCHIVE_SEC"]
JOURNAL = yaml.safe_load(
    (ROOT / "roles" / "sys-svc-journalctl" / "meta" / "services.yml").read_text()
)["svc-journalctl"]["max_retention_sec"]


def _admits(retention: object) -> bool:
    return holds(
        CAP,
        {
            "MCP_ADAPTER_JOURNAL_RETENTION_SEC": retention,
            "MCP_ADAPTER_AUDIT_RETENTION_SEC": AUDIT,
            "MCP_ADAPTER_JOURNAL_ARCHIVE_SEC": ARCHIVE,
        },
    )


class TestAuditRetention(unittest.TestCase):
    def test_the_shipped_journal_retention_is_admitted(self):
        self.assertTrue(_admits(JOURNAL))

    def test_a_journal_that_outlives_the_cap_by_its_archive_day_is_refused(self):
        self.assertTrue(_admits(str(AUDIT - ARCHIVE)))
        self.assertFalse(_admits(str(AUDIT - ARCHIVE + 1)))
        self.assertFalse(_admits(AUDIT))
