# covers: roles/sys-sysctl/** tests/unit/*/roles/sys-sysctl/** utils/** group_vars/** plugins/** library/** templates/**
"""Contract of sys-sysctl: the kernel.core_pattern default per distro family,
the container rule that keeps host-global keys out of a container, the drop-in
per owner and its directory and the idempotence of the real module. Each
contract carries a negative control that proves its checker can fail."""

import posixpath
import re
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from ._helpers import (
    CORE_KEY,
    CORENAME_MAX_SIZE,
    GLOBAL_KEYS,
    NAMESPACED_KEYS,
    _hub_context,
    _replay,
    _resolve,
    _role_vars,
    _run_sysctl_module,
    _sorts_last,
    _tasks,
    _writable_keys,
)


class TestCorePatternDefault(unittest.TestCase):
    def test_pipe_where_the_handler_exists(self):
        self.assertEqual(
            _resolve(handler_exists=True)["SYS_SYSCTL_PARAMETERS"][CORE_KEY],
            "|/usr/lib/systemd/systemd-coredump %P %u %g %s %t %c %h %d %F",
        )

    def test_file_in_the_dedicated_directory_elsewhere(self):
        resolved = _resolve(handler_exists=False)
        pattern = resolved["SYS_SYSCTL_PARAMETERS"][CORE_KEY]
        self.assertEqual(posixpath.dirname(pattern), resolved["SYS_SYSCTL_CORE_DIR"])
        self.assertTrue(posixpath.isabs(pattern))

    def test_both_defaults_fit_the_kernel_limit(self):
        for exists in (True, False):
            with self.subTest(handler_exists=exists):
                pattern = _resolve(handler_exists=exists)["SYS_SYSCTL_PARAMETERS"][
                    CORE_KEY
                ]
                self.assertLess(len(pattern.encode()), CORENAME_MAX_SIZE)

    def test_negative_control_relative_patterns_land_in_the_cwd(self):
        for pattern in ("core", "core.%e.%p"):
            with self.subTest(pattern=pattern):
                self.assertFalse(pattern.startswith("|") or posixpath.isabs(pattern))

    def test_constructor_applies_the_option_under_the_host_owner(self):
        resolved = _resolve()
        self.assertEqual(resolved["sys_sysctl_owner"], "host")
        self.assertEqual(
            resolved["sys_sysctl_parameters"], resolved["SYS_SYSCTL_PARAMETERS"]
        )
        self.assertEqual(resolved["sys_sysctl_file"], "/etc/sysctl.d/99-host.conf")


class TestContainerRule(unittest.TestCase):
    def test_namespaced_keys_are_written_in_a_container(self):
        for key in NAMESPACED_KEYS:
            with self.subTest(key=key):
                self.assertEqual(_writable_keys({key: "1"}, True), {key})

    def test_negative_control_global_keys_are_skipped_in_a_container(self):
        for key in GLOBAL_KEYS:
            with self.subTest(key=key):
                self.assertEqual(_writable_keys({key: "1"}, True), set())

    def test_every_key_is_written_on_a_host(self):
        keys = set(NAMESPACED_KEYS + GLOBAL_KEYS)
        self.assertEqual(_writable_keys(dict.fromkeys(keys, "1"), False), keys)

    def test_skipped_keys_are_the_complement(self):
        parameters = {"net.ipv4.ip_forward": "1", "vm.max_map_count": "262144"}
        resolved = _resolve({"sys_sysctl_parameters": parameters}, in_container=True)
        self.assertEqual(
            [i["key"] for i in resolved["sys_sysctl_skipped"]], ["vm.max_map_count"]
        )


class TestDropIn(unittest.TestCase):
    def test_one_dropin_per_owner_sorting_after_the_vendor_files(self):
        for owner in ("host", "runner", "wazuh-indexer", "wireguard"):
            with self.subTest(owner=owner):
                dropin = _resolve({"sys_sysctl_owner": owner})["sys_sysctl_file"]
                self.assertEqual(dropin, f"/etc/sysctl.d/99-{owner}.conf")
                self.assertTrue(_sorts_last(dropin))

    def test_negative_control_a_low_number_is_flagged(self):
        self.assertFalse(_sorts_last("/etc/sysctl.d/20-host.conf"))

    def test_owner_sysctl_is_refused(self):
        raw = _role_vars()
        self.assertIsNotNone(re.match(raw["SYS_SYSCTL_OWNER_PATTERN"], "wazuh-indexer"))
        self.assertIsNone(re.match(raw["SYS_SYSCTL_OWNER_PATTERN"], "../etc"))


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

    def test_nothing_is_created_when_no_key_is_writable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            context = _resolve(
                {
                    "sys_sysctl_parameters": {"vm.max_map_count": "262144"},
                    "sys_sysctl_file": str(root / "etc/sysctl.d/99-host.conf"),
                },
                in_container=True,
            )
            self.assertEqual(_replay(_tasks(), context, root), [])
            self.assertEqual(list(root.iterdir()), [])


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
