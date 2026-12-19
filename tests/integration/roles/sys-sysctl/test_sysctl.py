import importlib
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

_unit = importlib.import_module("tests.unit.python.roles.sys-sysctl.test_sysctl")
CORE_KEY = _unit.CORE_KEY
_resolve = _unit._resolve
_tasks = _unit._tasks
_replay = _unit._replay
_run_sysctl_module = _unit._run_sysctl_module


def _hub_context(root):
    return _resolve(
        {
            "sys_sysctl_owner": "wireguard",
            "sys_sysctl_parameters": {"net.ipv4.ip_forward": "1"},
            "sys_sysctl_file": str(root / "etc/sysctl.d/99-wireguard.conf"),
        },
        in_container=True,
    )


class TestDropInDirectory(unittest.TestCase):
    def _first_write(self, tasks):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            context = _hub_context(root)
            results = _replay(tasks, context, root)
            dropin = Path(context["sys_sysctl_file"])
            written = read_text(str(dropin)) if dropin.exists() else None
        return results, written

    def test_the_first_write_creates_the_missing_dropin_directory(self):
        results, written = self._first_write(_tasks())
        self.assertEqual([result.get("failed", False) for result in results], [False])
        self.assertEqual(written.splitlines(), ["net.ipv4.ip_forward=1"])

    def test_negative_control_without_the_directory_step_the_write_fails(self):
        tasks = [task for task in _tasks() if "ansible.builtin.file" not in task]
        results, written = self._first_write(tasks)
        self.assertTrue(results[0]["failed"])
        self.assertIn("No such file or directory", results[0]["msg"])
        self.assertIn(".ansible_m_sysctl_", results[0]["msg"])
        self.assertIsNone(written)

    def test_negative_control_a_directory_step_after_the_write_is_too_late(self):
        tasks = _tasks()
        late = [t for t in tasks if "ansible.builtin.file" not in t] + [
            t for t in tasks if "ansible.builtin.file" in t
        ]
        results, written = self._first_write(late)
        self.assertTrue(results[0]["failed"])
        self.assertIsNone(written)


class TestIdempotence(unittest.TestCase):
    def test_second_run_reports_no_change(self):
        pattern = _resolve()["SYS_SYSCTL_PARAMETERS"][CORE_KEY]
        with tempfile.TemporaryDirectory() as tmp:
            dropin = Path(tmp) / "99-host.conf"
            self.assertTrue(_run_sysctl_module(dropin, pattern)["changed"])
            self.assertFalse(_run_sysctl_module(dropin, pattern)["changed"])
            self.assertEqual(
                read_text(str(dropin)).splitlines(), [f"{CORE_KEY}={pattern}"]
            )

    def test_negative_control_a_drifted_value_is_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            dropin = Path(tmp) / "99-host.conf"
            _run_sysctl_module(dropin, "|/a")
            self.assertTrue(_run_sysctl_module(dropin, "/b")["changed"])

    def test_retiring_drops_the_old_line_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            retired = Path(tmp) / "sysctl.conf"
            _run_sysctl_module(retired, "1", name="net.ipv4.ip_forward")
            first = _run_sysctl_module(retired, None, "absent", "net.ipv4.ip_forward")
            second = _run_sysctl_module(retired, None, "absent", "net.ipv4.ip_forward")
            self.assertTrue(first["changed"])
            self.assertFalse(second["changed"])
            self.assertNotIn("net.ipv4.ip_forward", read_text(str(retired)) + "\n")

    def test_retiring_a_missing_file_creates_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "sysctl.conf"
            result = _run_sysctl_module(missing, None, "absent", "net.ipv4.ip_forward")
            self.assertFalse(result["changed"])
            self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
