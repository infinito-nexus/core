from __future__ import annotations

import importlib
import stat
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.sys-svc-compose.library.test_compose_instance_prepare"
)


class ComposeInstancePrepareTests(unittest.TestCase):
    setUp = _unit.ComposeInstancePrepareTests.setUp
    tearDown = _unit.ComposeInstancePrepareTests.tearDown
    _fake_compose = _unit.ComposeInstancePrepareTests._fake_compose
    _args = _unit.ComposeInstancePrepareTests._args
    _run = _unit.ComposeInstancePrepareTests._run
    _recorded = _unit.ComposeInstancePrepareTests._recorded

    def test_creates_missing_directories_with_the_mode(self):
        result = self._run(self._args())
        self.assertTrue(result["changed"])
        self.assertEqual(
            result["changed_paths"],
            [str(self.instance), str(self.instance / "volumes")],
        )
        self.assertEqual(stat.S_IMODE(self.instance.stat().st_mode), 0o755)

    def test_existing_directories_are_unchanged(self):
        self._run(self._args())
        result = self._run(self._args())
        self.assertFalse(result["changed"])
        self.assertEqual(result["changed_paths"], [])

    def test_probe_never_reports_changed_on_its_own(self):
        self._run(self._args())
        self.marker.write_text("", encoding="utf-8")
        result = self._run(self._args())
        self.assertFalse(result["changed"])

    def test_pending_is_true_when_the_marker_exists(self):
        self.instance.mkdir(parents=True)
        self.marker.write_text("", encoding="utf-8")
        self.assertTrue(self._run(self._args())["pending"])

    def test_pending_is_false_without_the_marker(self):
        self.assertFalse(self._run(self._args())["pending"])

    def test_pending_counts_a_dangling_symlink_like_stat(self):
        self.instance.mkdir(parents=True)
        self.marker.symlink_to(self.root / "gone")
        self.assertTrue(self._run(self._args())["pending"])

    def test_running_reports_compose_ps_output_without_trailing_newlines(self):
        self._fake_compose(stdout="abc\ndef\n", stderr="warn\n", rc=0)
        running = self._run(self._args())["running"]
        self.assertEqual(running, {"rc": 0, "stdout": "abc\ndef", "stderr": "warn"})

    def test_running_runs_ps_with_the_running_filter_in_the_instance(self):
        self._run(self._args())
        self.assertEqual(
            self._recorded(),
            [str(self.instance), "ps", "-q", "--filter", "status=running"],
        )

    def test_running_reports_a_failing_ps_without_failing_the_module(self):
        self._fake_compose(stdout="", stderr="no configuration file provided", rc=1)
        result = self._run(self._args())
        self.assertNotIn("failed", result)
        self.assertEqual(result["running"]["rc"], 1)
        self.assertEqual(result["running"]["stderr"], "no configuration file provided")

    def test_diff_mode_lists_each_created_directory(self):
        result = self._run(self._args(), diff=True)
        self.assertEqual(len(result["diff"]), 2)
        self.assertEqual(result["diff"][0]["after"]["state"], "directory")


if __name__ == "__main__":
    unittest.main()
