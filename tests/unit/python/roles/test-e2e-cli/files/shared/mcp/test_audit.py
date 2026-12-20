from __future__ import annotations

import importlib.util
import io
import json
import unittest
from unittest.mock import patch

from . import PROJECT_ROOT

MODULE_PATH = PROJECT_ROOT / "roles/test-e2e-cli/files/shared/mcp/audit.py"
CONSUMER = "test-e2e-cli"
PROBE = "mcp-probe-1"
TOOL = "a_list"


def load():
    spec = importlib.util.spec_from_file_location("probe_audit", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def record(consumer=CONSUMER, correlation_id=PROBE, tool=TOOL, status="ok"):
    return json.dumps(
        {
            "provider": "web-app-example",
            "consumer": consumer,
            "tool": tool,
            "status": status,
            "duration_ms": 3,
            "correlation_id": correlation_id,
        }
    )


class TestAuditVerdict(unittest.TestCase):
    def setUp(self):
        self.module = load()

    def marker(self, *lines):
        return self.module.verdict(list(lines), CONSUMER, PROBE, TOOL)[0]

    def test_a_record_naming_the_probe_passes(self):
        self.assertEqual(self.module.OK, self.marker("starting", record()))

    def test_a_record_naming_another_consumer_is_rejected(self):
        self.assertEqual(
            self.module.REJECTED, self.marker(record(consumer="shared-bearer"))
        )

    def test_another_probes_record_does_not_count(self):
        self.assertEqual(
            self.module.PENDING, self.marker(record(correlation_id="mcp-probe-0"))
        )

    def test_a_failed_call_alone_keeps_waiting(self):
        self.assertEqual(
            self.module.PENDING, self.marker(record(status="upstream_error"))
        )

    def test_a_later_ok_record_settles_an_earlier_failure(self):
        self.assertEqual(
            self.module.OK,
            self.marker(record(status="upstream_error"), record()),
        )

    def test_a_record_of_another_tool_does_not_count(self):
        self.assertEqual(self.module.PENDING, self.marker(record(tool="a_get")))

    def test_lines_that_are_not_json_objects_are_skipped(self):
        self.assertEqual(self.module.OK, self.marker("[1, 2]", "{broken", "", record()))


UI = "web-app-openwebui"


class TestConsumerVerdict(unittest.TestCase):
    def setUp(self):
        self.module = load()

    def marker(self, *lines):
        return self.module.consumer_verdict(list(lines), UI)[0]

    def test_any_outcome_of_a_ui_call_passes(self):
        self.assertEqual(self.module.OK, self.marker(record(consumer=UI)))
        self.assertEqual(
            self.module.OK,
            self.marker(record(consumer=UI, status="upstream_error", tool="a_get")),
        )

    def test_records_of_other_consumers_keep_waiting(self):
        self.assertEqual(
            self.module.PENDING,
            self.marker(record(), record(consumer="shared-bearer"), "{broken"),
        )


class TestAuditMain(unittest.TestCase):
    def run_main(self, log, env_overrides=None):
        module = load()
        env = {
            "MCP_AUDIT_CONSUMER": CONSUMER,
            "MCP_CORRELATION_ID": PROBE,
            "MCP_READ_TOOL": TOOL,
            **(env_overrides or {}),
        }
        with (
            patch.dict("os.environ", env, clear=False),
            patch.object(module.sys, "stdin", io.StringIO(log)),
            patch.object(module.sys, "stdout", io.StringIO()) as out,
            self.assertRaises(SystemExit) as exit_,
        ):
            module.main()
        return exit_.exception.code, out.getvalue()

    def test_an_audited_probe_exits_zero(self):
        code, out = self.run_main(record() + "\n")
        self.assertEqual(0, code)
        self.assertTrue(out.startswith("OK"))

    def test_a_misattributed_probe_exits_non_zero_with_the_marker(self):
        code, out = self.run_main(record(consumer="unknown") + "\n")
        self.assertEqual(1, code)
        self.assertTrue(out.startswith("REJECTED"))

    def test_an_empty_correlation_id_reads_any_record_of_the_consumer(self):
        ui_only = {"MCP_AUDIT_CONSUMER": UI, "MCP_CORRELATION_ID": ""}
        code, _out = self.run_main(
            record(consumer=UI, correlation_id="x") + "\n", ui_only
        )
        self.assertEqual(0, code)
        code, out = self.run_main(record() + "\n", ui_only)
        self.assertEqual(1, code)
        self.assertTrue(out.startswith("PENDING"))


if __name__ == "__main__":
    unittest.main()
