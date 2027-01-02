from __future__ import annotations

import importlib.util
import unittest

from utils.cache.files import PROJECT_ROOT

_SPEC = importlib.util.spec_from_file_location(
    "compose_diagnosis",
    PROJECT_ROOT / "roles/sys-svc-compose/filter_plugins/compose_diagnosis.py",
)
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

diagnose_targets = _MODULE.diagnose_targets
diagnosis_report = _MODULE.diagnosis_report


class TestDiagnoseTargets(unittest.TestCase):
    def test_the_marker_is_found_on_either_stream(self) -> None:
        for stream in ("stdout", "stderr"):
            with self.subTest(stream=stream):
                gate = {stream: "not converged: a b\r\ndiagnose: label=a label=b\r\n"}
                self.assertEqual(diagnose_targets(gate), ["label=a", "label=b"])

    def test_every_marker_line_counts_and_a_repeated_target_counts_once(self) -> None:
        gate = {"stdout": "diagnose: id=1\nother\ndiagnose: id=2 id=1\n"}
        self.assertEqual(diagnose_targets(gate), ["id=1", "id=2"])

    def test_a_result_without_output_names_nothing(self) -> None:
        for gate in (None, {}, {"stdout": None, "msg": "timed out"}):
            with self.subTest(gate=gate):
                self.assertEqual(diagnose_targets(gate), [])


class TestDiagnosisReport(unittest.TestCase):
    def test_the_verdict_the_tasks_and_every_node_with_output_are_told(self) -> None:
        report = diagnosis_report(
            [
                {"diagnose_node": "n1", "stdout": "line one\r\n  a\u2028node n9\r\n"},
                {"diagnose_node": "n2", "stdout": "", "rc": 0},
                {"diagnose_node": "n3", "unreachable": True, "msg": "raw detail"},
                {"diagnose_node": "n4", "stdout": "", "rc": 127},
                {"diagnose_node": "n5", "msg": "the script never started"},
            ],
            "the stack 'demo'",
            {"stderr": "not converged: demo_web\ndiagnose: label=demo_web\n"},
            {"stdout": "tasks of demo_web\n  exit=3\n"},
        )
        self.assertEqual(
            report.split("\n\n"),
            [
                "the stack 'demo' did not come up.\nnot converged: demo_web",
                "tasks of demo_web\n  exit=3",
                "node n1\nline one\n  a\u2028node n9",
                "node n3\nnot reachable, so nothing was read there",
                "node n4\nthe diagnosis itself failed, exit code 127",
                "node n5\nthe diagnosis itself failed, exit code None",
            ],
        )

    def test_a_gate_without_a_result_still_names_the_subject(self) -> None:
        self.assertEqual(
            diagnosis_report([], "the stack 'demo'", {}, None),
            "the stack 'demo' did not come up.",
        )


if __name__ == "__main__":
    unittest.main()
