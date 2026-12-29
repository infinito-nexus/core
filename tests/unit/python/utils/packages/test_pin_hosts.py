# covers: utils/packages/pin.py
import tomllib
import unittest

from tests.utils.package_host import PackageHost
from utils.packages.pin import PinError
from utils.packages.pin_hosts import DNF_CONF, VERSIONLOCK, host_package

VERSION = "1.10-1"


def _lock(name: str, version: str) -> str:
    return (
        f'[[packages]]\nname = "{name}"\ncomment = "by hand"\n'
        f'[[packages.conditions]]\nkey = "evr"\ncomparator = "="\nvalue = "{version}"\n'
    )


class TestReading(unittest.TestCase):
    def _answering(self, pkg_mgr, answer):
        def query(argv):
            files = PackageHost(pkg_mgr, {}, {}, "i ")
            return files.query(argv) if "cat" in argv else answer

        return host_package("example", pkg_mgr, query)

    def test_an_answer_nobody_can_read_stops_instead_of_counting_as_missing(self):
        for pkg_mgr in ("apt", "dnf", "dnf5"):
            for answer in ({}, {"skipped": True}, {"rc": 2, "stderr": "broken"}):
                with (
                    self.subTest(pkg_mgr=pkg_mgr, answer=answer),
                    self.assertRaisesRegex(PinError, "example"),
                ):
                    self._answering(pkg_mgr, answer)

    def test_several_installed_versions_cannot_be_held(self):
        for pkg_mgr, lines in (("apt", "1.0-1\tii \n1.1-1\tii "), ("dnf", "1\n2")):
            with (
                self.subTest(pkg_mgr=pkg_mgr),
                self.assertRaisesRegex(PinError, "several versions"),
            ):
                self._answering(pkg_mgr, {"rc": 0, "stdout": lines})

    def test_two_architectures_of_one_version_are_one_version(self):
        for pkg_mgr, line in (("apt", f"{VERSION}\tii "), ("dnf", VERSION)):
            with self.subTest(pkg_mgr=pkg_mgr):
                answer = {"rc": 0, "stdout": f"{line}\n{line}"}
                self.assertEqual(self._answering(pkg_mgr, answer).version, VERSION)

    def test_an_epoch_of_zero_is_no_part_of_the_version(self):
        for printed, version in ((f"0:{VERSION}", VERSION), ("2:1-1", "2:1-1")):
            with self.subTest(printed=printed):
                answer = {"rc": 0, "stdout": printed}
                self.assertEqual(self._answering("dnf", answer).version, version)

    def test_a_comparison_nobody_can_read_is_not_taken_for_older(self):
        for pkg_mgr in ("apt", "dnf", "dnf5"):
            package = PackageHost(pkg_mgr, {"example": VERSION}, {}, "i ").read(
                "example"
            )
            package._query = lambda _argv: {"rc": 2, "stdout": "", "stderr": "broken"}
            with (
                self.subTest(pkg_mgr=pkg_mgr),
                self.assertRaisesRegex(PinError, "cannot compare"),
            ):
                package.newer_than("1.0-1")

    def test_a_manager_that_cannot_hold_is_refused(self):
        for pkg_mgr in ("pacman", ""):
            with self.subTest(pkg_mgr=pkg_mgr), self.assertRaises(PinError):
                PackageHost(pkg_mgr, {}, {}, "i ").read("example")


class TestApt(unittest.TestCase):
    def test_only_a_fully_installed_package_is_settled(self):
        for flags, version, settled in (
            ("i ", VERSION, True),
            ("F ", VERSION, False),
            ("c ", None, False),
        ):
            with self.subTest(flags=flags):
                package = PackageHost("apt", {"example": VERSION}, {}, flags).read(
                    "example"
                )
                self.assertEqual((package.version, package.settled), (version, settled))


class TestDnfHold(unittest.TestCase):
    CONF = "[main]\ngpgcheck=1\nexcludepkgs=docker-ce, {}\n[other]\nexcludepkgs=x"

    def _host(self, conf):
        return PackageHost("dnf", {"example": VERSION}, {DNF_CONF: conf}, "i ")

    def _excluded(self, host):
        return host.files[DNF_CONF].split("excludepkgs=")[1].splitlines()[0]

    def test_the_hold_joins_the_names_already_excluded(self):
        host = self._host(self.CONF.format("runc"))
        host.run(host.read("example").hold())
        self.assertEqual(self._excluded(host), "docker-ce,runc,example")
        self.assertTrue(host.held("example"))

    def test_the_release_keeps_every_other_name(self):
        host = self._host(self.CONF.format("example"))
        host.run(host.read("example").release())
        self.assertEqual(self._excluded(host), "docker-ce")
        self.assertFalse(host.held("example"))

    def test_the_last_name_takes_the_option_with_it(self):
        host = self._host("[main]\nexcludepkgs=example")
        host.run(host.read("example").release())
        self.assertEqual(host.files[DNF_CONF], "[main]")

    def test_an_option_over_several_lines_is_not_rewritten(self):
        for change in ("release", "hold"):
            package = self._host("[main]\nexcludepkgs=docker-ce\n  example").read(
                "example" if change == "release" else "other"
            )
            with (
                self.subTest(change=change),
                self.assertRaisesRegex(PinError, "one line"),
            ):
                getattr(package, change)()

    def test_a_configuration_nobody_can_read_is_not_overwritten(self):
        for answer in (
            {"rc": 1, "stderr": "cat: /etc/dnf/dnf.conf: Permission denied"},
            {"rc": 0, "stdout": "excludepkgs=outside-of-a-section"},
        ):
            host = self._host("")
            with (
                self.subTest(answer=answer),
                self.assertRaisesRegex(PinError, DNF_CONF),
            ):
                host_package(
                    "example",
                    "dnf",
                    lambda argv, a=answer, h=host: (
                        a if "cat" in argv else h.query(argv)
                    ),
                )


class TestDnf5Hold(unittest.TestCase):
    def _host(self, version, lock):
        files = {} if lock is None else {VERSIONLOCK: lock}
        return PackageHost("dnf5", {"example": version}, files, "i ")

    def _locked(self, host):
        document = tomllib.loads(host.files[VERSIONLOCK])
        self.assertEqual(document["version"], "1.0")
        return {
            lock["name"]: [
                (c["key"], c["comparator"], c["value"]) for c in lock["conditions"]
            ]
            for lock in document.get("packages", [])
        }

    def test_the_lock_allows_the_installed_version_and_no_other(self):
        for version, locked in ((VERSION, f"0:{VERSION}"), ("2:1.1-1", "2:1.1-1")):
            with self.subTest(version=version):
                host = self._host(version, None)
                host.run(host.read("example").hold())
                self.assertEqual(
                    self._locked(host), {"example": [("evr", "=", locked)]}
                )
                self.assertEqual(host.read("example").hold(), [])

    def test_a_lock_set_by_hand_is_replaced_and_every_other_one_stays(self):
        by_hand = _lock("example", "0:1.0-1") + _lock("other", "0:3-1")
        for head in ("", 'version = "1.0"\n\n'):
            with self.subTest(head=head):
                host = self._host(VERSION, head + by_hand)
                host.run(host.read("example").release())
                self.assertEqual(self._locked(host), {"other": [("evr", "=", "0:3-1")]})
                host.run(host.read("example").hold())
                self.assertEqual(
                    self._locked(host),
                    {
                        "other": [("evr", "=", "0:3-1")],
                        "example": [("evr", "=", f"0:{VERSION}")],
                    },
                )

    def test_a_lock_file_nobody_can_take_apart_is_not_overwritten(self):
        for text in ("[[pack", 'packages = [{name = "example"}]'):
            with (
                self.subTest(text=text),
                self.assertRaisesRegex(PinError, VERSIONLOCK),
            ):
                self._host(VERSION, text).read("example").hold()


if __name__ == "__main__":
    unittest.main()
