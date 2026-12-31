# covers: utils/packages/pin.py utils/packages/pin_hosts.py
import unittest

from tests.utils.package_host import PackageHost
from utils.packages.calls import MANAGER_ARGS
from utils.packages.pin import Pin, PinError
from utils.packages.pin_hosts import DNF_CONF, VERSIONLOCK
from utils.packages.pin_run import PinRun

OLD, WANTED, NEW = "1.9-1", "1.10-1", "1.11-1"
INSTALLS = {"ansible.builtin.apt", "ansible.builtin.dnf", "ansible.builtin.dnf5"}


class _OnApt(unittest.TestCase):
    pkg_mgr = "apt"

    def _host(self, **versions):
        return PackageHost(self.pkg_mgr, versions, {}, "i ")

    def _hold(self, host, *names):
        for name in names:
            host.run(host.read(name).hold())
        host.calls.clear()

    def _install(self, host, version, names=("example",), down=False, check=False):
        host.calls.clear()
        return PinRun(host.read, host.run, check).install(Pin(names, version, down))

    def _remove(self, host, check=False):
        return PinRun(host.read, host.run, check).remove(("example",))

    def _message(self, results):
        return " ".join(str(r.get("msg")) for r in results if r.get("failed"))


class TestInstallWithApt(_OnApt):
    def test_the_first_run_installs_and_holds_and_the_second_does_nothing(self):
        host = self._host()
        self.assertTrue(any(r["changed"] for r in self._install(host, WANTED)))
        self.assertEqual(host.versions, {"example": WANTED})
        self.assertTrue(host.held("example"))
        again = self._install(host, WANTED)
        self.assertEqual([r["changed"] for r in again], [False])
        self.assertEqual(host.calls, [])

    def test_a_held_package_moves_up_and_is_held_again(self):
        host = self._host(example=OLD)
        self._hold(host, "example")
        self._install(host, WANTED)
        self.assertEqual(host.versions, {"example": WANTED})
        self.assertTrue(host.held("example"))
        self.assertEqual(self._install(host, WANTED)[0]["changed"], False)

    def test_moving_down_is_refused_with_both_versions_and_touches_nothing(self):
        host = self._host(example=NEW)
        self._hold(host, "example")
        with self.assertRaises(PinError) as caught:
            self._install(host, WANTED)
        for word in (NEW, WANTED, "allow_downgrade"):
            self.assertIn(word, str(caught.exception))
        self.assertEqual(host.calls, [])

    def test_the_switch_moves_it_down_and_holds_it_there(self):
        host = self._host(example=NEW)
        self._install(host, WANTED, down=True)
        self.assertEqual(host.versions, {"example": WANTED})
        self.assertTrue(host.held("example"))

    def test_packages_of_one_entry_move_in_one_step(self):
        names = ("example", "example-common")
        host = self._host(**dict.fromkeys(names, OLD))
        self._hold(host, *names)
        self._install(host, WANTED, names)
        installs = [c for c in host.calls if c.module in INSTALLS]
        self.assertEqual(len(installs), 1)
        self.assertEqual(host.versions, dict.fromkeys(names, WANTED))
        self.assertTrue(all(host.held(name) for name in names))

    def test_a_newer_version_with_a_lower_release_moves_up(self):
        for old, new in (("2.0-3", "2.0.1-1"), ("1.9-1", "1:1.0-1")):
            host = self._host(example=old)
            self.assertEqual(self._message(self._install(host, new)), "")
            self.assertEqual(host.versions, {"example": new})

    def test_another_held_package_stays_held(self):
        host = self._host(example=OLD, other=OLD)
        self._hold(host, "example", "other")
        self._install(host, WANTED)
        self.assertEqual(host.versions, {"example": WANTED, "other": OLD})
        self.assertTrue(host.held("other"))

    def test_a_version_the_manager_did_not_bring_is_a_failure(self):
        for left in (OLD, f"2:{WANTED}"):
            host = self._host()
            host.leaves = left
            message = self._message(self._install(host, WANTED))
            self.assertIn(f"example is at {left}", message)
            self.assertIn(f"declared is {WANTED}", message)

    def test_a_failed_move_says_why_and_leaves_the_package_held(self):
        host = self._host(example=OLD)
        self._hold(host, "example")
        host.failures[host.pkg_mgr] = {
            "failed": True,
            "msg": "Depsolve Error occurred",
            "failures": ["No package example-1.10-1 available."],
        }
        message = self._message(self._install(host, WANTED))
        for word in ("example", WANTED, "Depsolve", "No package example-1.10-1"):
            self.assertIn(word, message)
        self.assertEqual(host.versions, {"example": OLD})
        self.assertTrue(host.held("example"))

    def test_nothing_is_installed_while_the_hold_cannot_be_lifted(self):
        modules = {"apt": "dpkg_selections", "dnf": "ini_file", "dnf5": "copy"}
        host = self._host(example=OLD)
        self._hold(host, "example")
        host.failures[modules[host.pkg_mgr]] = {"failed": True, "msg": "read-only"}
        self.assertIn("read-only", self._message(self._install(host, WANTED)))
        self.assertFalse([c for c in host.calls if c.module in INSTALLS])

    def test_a_hold_that_fails_is_reported_as_such(self):
        host = self._host()
        modules = {"apt": "dpkg_selections", "dnf": "ini_file", "dnf5": "copy"}
        host.failures[modules[host.pkg_mgr]] = {"failed": True, "msg": "read-only"}
        self.assertEqual(self._message(self._install(host, WANTED)), "read-only")
        self.assertEqual(host.versions, {"example": WANTED})

    def test_check_mode_names_the_move_and_runs_nothing(self):
        for versions in ({}, {"example": OLD}):
            host = self._host(**versions)
            results = self._install(host, WANTED, check=True)
            self.assertEqual([r["changed"] for r in results], [True])
            self.assertIn(WANTED, results[0]["msg"])
            self.assertEqual(host.calls, [])

    def test_check_mode_still_refuses_to_move_down(self):
        host = self._host(example=NEW)
        with self.assertRaises(PinError):
            self._install(host, WANTED, check=True)


class TestRemovalWithApt(_OnApt):
    def test_a_held_package_is_removed(self):
        host = self._host(example=OLD)
        self._hold(host, "example")
        self.assertEqual(self._message(self._remove(host)), "")
        self.assertEqual(host.versions, {})
        self.assertFalse(host.held("example"))

    def test_a_failed_removal_leaves_the_package_held(self):
        host = self._host(example=OLD)
        self._hold(host, "example")
        host.failures["package"] = {"failed": True, "msg": "prerm failed"}
        self.assertIn("prerm failed", self._message(self._remove(host)))
        self.assertTrue(host.held("example"))

    def test_check_mode_names_the_removal_of_a_held_package(self):
        host = self._host(example=OLD)
        self._hold(host, "example")
        self.assertEqual([r["changed"] for r in self._remove(host, check=True)], [True])
        self.assertEqual(host.calls, [])


class TestInstallWithDnf(TestInstallWithApt):
    pkg_mgr = "dnf"


class TestInstallWithDnf5(TestInstallWithApt):
    pkg_mgr = "dnf5"


class TestRemovalWithDnf(TestRemovalWithApt):
    pkg_mgr = "dnf"


class TestRemovalWithDnf5(TestRemovalWithApt):
    pkg_mgr = "dnf5"


class TestUnwritableHold(unittest.TestCase):
    def test_a_host_that_cannot_hold_the_package_is_left_as_it_is(self):
        for pkg_mgr, path, text in (
            ("dnf", DNF_CONF, "[main]\nexcludepkgs=docker-ce\n  runc"),
            ("dnf5", VERSIONLOCK, 'packages = [{name = "other"}]'),
        ):
            for check in (True, False):
                host = PackageHost(pkg_mgr, {"example": OLD}, {path: text}, "i ")
                run = PinRun(host.read, host.run, check)
                with (
                    self.subTest(pkg_mgr=pkg_mgr, check=check),
                    self.assertRaisesRegex(PinError, path),
                ):
                    run.install(Pin(("example",), WANTED))
                self.assertEqual(host.calls, [])


class TestUnreadableAfterTheMove(unittest.TestCase):
    NAMES = ("broken", "whole")

    def _held_host(self, pkg_mgr):
        host = PackageHost(pkg_mgr, dict.fromkeys(self.NAMES, OLD), {}, "i ")
        for name in self.NAMES:
            host.run(host.read(name).hold())
        host.calls.clear()
        return host

    def _run_leaving_two_versions(self, host):
        def run(calls):
            results = host.run(calls)
            if any(call.module in INSTALLS for call in calls):
                host.versions["broken"] = f"{WANTED}\n{OLD}"
            return results

        return run

    def test_the_reason_stays_and_the_other_package_is_held_again(self):
        for pkg_mgr in ("dnf", "dnf5"):
            with self.subTest(pkg_mgr=pkg_mgr):
                host = self._held_host(pkg_mgr)
                host.failures[pkg_mgr] = {"failed": True, "msg": "scriptlet"}
                run = self._run_leaving_two_versions(host)
                results = PinRun(host.read, run, False).install(Pin(self.NAMES, WANTED))
                said = " ".join(str(r.get("msg")) for r in results)
                self.assertIn("scriptlet", said)
                self.assertIn("broken is installed in several versions", said)
                self.assertTrue(any(r.get("changed") for r in results))
                self.assertTrue(host.held("whole"))

    def test_an_unreadable_package_stops_a_removal_before_any_hold_is_lifted(self):
        for pkg_mgr in ("dnf", "dnf5"):
            with self.subTest(pkg_mgr=pkg_mgr):
                host = self._held_host(pkg_mgr)
                host.versions["broken"] = f"{WANTED}\n{OLD}"
                with self.assertRaisesRegex(PinError, "several versions"):
                    PinRun(host.read, host.run, False).remove(("whole", "broken"))
                self.assertEqual(host.calls, [])
                self.assertTrue(host.held("whole"))

    def _losing_the_second_answer(self, host):
        asked = []

        def read(name):
            asked.append(name)
            if name == "broken" and asked.count(name) == 2:
                raise PinError("no answer")
            return host.read(name)

        return read

    def test_a_lost_answer_between_two_releases_loses_no_hold(self):
        names = ("whole", "broken")
        steps = {
            "install": lambda run: run.install(Pin(names, WANTED)),
            "remove": lambda run: run.remove(names),
        }
        for pkg_mgr in ("apt", "dnf", "dnf5"):
            for step, start in steps.items():
                with self.subTest(pkg_mgr=pkg_mgr, step=step):
                    host = self._held_host(pkg_mgr)
                    read = self._losing_the_second_answer(host)
                    results = start(PinRun(read, host.run, False))
                    said = " ".join(str(r.get("msg")) for r in results)
                    self.assertIn("no answer", said)
                    self.assertTrue(any(r.get("failed") for r in results))
                    self.assertEqual(host.versions, dict.fromkeys(self.NAMES, OLD))
                    self.assertTrue(host.held("whole") and host.held("broken"))


class TestDowngradesOfOthers(_OnApt):
    def test_apt_may_move_other_packages_down_only_when_declared(self):
        for down in (True, False):
            host = self._host(example=NEW if down else OLD)
            self._install(host, WANTED, down=down)
            install = next(c for c in host.calls if c.module in INSTALLS)
            self.assertIs(install.args["allow_downgrade"], down)


class TestRecommendedPackages(_OnApt):
    def test_apt_brings_none_of_them_along(self):
        host = self._host()
        self._install(host, WANTED)
        self.assertLessEqual(MANAGER_ARGS["apt"].items(), host.calls[0].args.items())


if __name__ == "__main__":
    unittest.main()
