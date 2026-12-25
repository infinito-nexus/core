from __future__ import annotations

import configparser
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/update/files/shell/centos_mirror.sh"
FIXTURES = Path(__file__).parent / "fixtures"
REPO_DIR = "/etc/yum.repos.d"
BASE = "centos.repo"
ADDONS = "centos-addons.repo"
EPEL = "epel.repo"
SHIPPED = {
    BASE: read_text(str(FIXTURES / "base.repo")),
    ADDONS: read_text(str(FIXTURES / "addons.repo")),
    EPEL: read_text(str(FIXTURES / "epel.repo")),
}
CENTOS_MASTER = "https://mirror.stream.centos.org"
EPEL_MASTER = "https://dl.fedoraproject.org/pub/epel"


def parse(text: str) -> dict[str, dict[str, str]]:
    """
    Args:
        text: content of a repo file.

    Returns:
        The active options of every repository.
    """
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    return {name: dict(parser[name]) for name in parser.sections()}


def without_source(text: str) -> dict[str, dict[str, str]]:
    """
    Args:
        text: content of a repo file.

    Returns:
        Every option but the ones that name where the packages come from.
    """
    return {
        name: {
            key: value
            for key, value in options.items()
            if key not in ("baseurl", "metalink")
        }
        for name, options in parse(text).items()
    }


class TestCentosMirror(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo_dir = Path(tmp.name) / "yum.repos.d"
        self.repo_dir.mkdir()
        source = read_text(str(SCRIPT))
        self.assertIn(REPO_DIR, source)
        self.script = Path(tmp.name) / "centos_mirror.sh"
        self.script.write_text(source.replace(REPO_DIR, str(self.repo_dir)))

    def ship(self, **changed: str) -> None:
        for name, text in {**SHIPPED, **changed}.items():
            (self.repo_dir / name).write_text(text)

    def files(self) -> dict[str, str]:
        return {
            path.name: path.read_text()  # nocheck: cache-read tempdir
            for path in self.repo_dir.iterdir()
        }

    def pin(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script)], capture_output=True, text=True, check=False
        )

    def pinned(self) -> dict[str, dict[str, str]]:
        """
        Returns:
            The options of every repository after a run on the shipped files.
        """
        self.ship()
        done = self.pin()
        self.assertEqual(done.returncode, 0, done.stderr)
        return {
            name: options
            for text in self.files().values()
            for name, options in parse(text).items()
        }

    def test_packages_debug_and_source_each_read_their_own_folder(self) -> None:
        repos = self.pinned()
        for name, url in (
            ("baseos", f"{CENTOS_MASTER}/$stream/BaseOS/$basearch/os/"),
            ("crb-debug", f"{CENTOS_MASTER}/$stream/CRB/$basearch/debug/tree/"),
            ("rt-source", f"{CENTOS_MASTER}/$stream/RT/source/tree/"),
            (
                "extras-common",
                f"{CENTOS_MASTER}/SIGs/$stream/extras/$basearch/extras-common/",
            ),
            (
                "extras-common-source",
                f"{CENTOS_MASTER}/SIGs/$stream/extras/source/extras-common/",
            ),
            ("epel", f"{EPEL_MASTER}/$releasever/Everything/$basearch/"),
            ("epel-source", f"{EPEL_MASTER}/$releasever/Everything/source/tree/"),
        ):
            with self.subTest(repository=name):
                self.assertEqual(repos[name].get("baseurl"), url)

    def test_no_repository_keeps_its_redirector_or_shares_a_folder(self) -> None:
        repos = self.pinned()
        self.assertEqual([name for name in repos if "metalink" in repos[name]], [])
        urls = [options.get("baseurl") for options in repos.values()]
        self.assertCountEqual(urls, set(urls))

    def test_signature_checks_and_every_other_option_stay_as_shipped(self) -> None:
        self.pinned()
        for name, text in self.files().items():
            with self.subTest(file=name):
                self.assertEqual(without_source(text), without_source(SHIPPED[name]))

    def test_a_second_run_changes_nothing_and_says_nothing(self) -> None:
        self.ship()
        self.pin()
        after_first = self.files()
        second = self.pin()
        self.assertEqual((second.returncode, second.stdout), (0, ""), second.stderr)
        self.assertEqual(self.files(), after_first)

    def test_the_output_names_everything_it_pinned_so_the_task_reports_a_change(
        self,
    ) -> None:
        self.ship()
        redirected = re.findall(
            r"\?repo=(centos-[^&]+)&", SHIPPED[BASE] + SHIPPED[ADDONS]
        )
        self.assertCountEqual(self.pin().stdout.splitlines(), [*redirected, EPEL])

    def test_a_host_that_is_not_centos_keeps_its_epel_file(self) -> None:
        (self.repo_dir / EPEL).write_text(SHIPPED[EPEL])
        done = self.pin()
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)
        self.assertEqual(self.files(), {EPEL: SHIPPED[EPEL]})

    def test_an_epel_file_that_lacks_one_template_is_refused_and_kept(self) -> None:
        lines = SHIPPED[EPEL].splitlines(keepends=True)
        template = next(line for line in lines if line.startswith("#baseurl="))
        lines.remove(template)
        self.ship(**{EPEL: "".join(lines)})
        done = self.pin()
        self.assertNotEqual(done.returncode, 0, "epel would lose its only source")
        self.assertIn(EPEL, done.stderr)
        self.assertEqual(self.files()[EPEL], "".join(lines))


if __name__ == "__main__":
    unittest.main()
