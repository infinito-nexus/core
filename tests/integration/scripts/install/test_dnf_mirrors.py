# covers: scripts/install/dnf-mirrors.sh meta/mirrors/fedora.txt
from __future__ import annotations

import configparser
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from utils.cache.files import PROJECT_ROOT, read_text
from utils.mirrors import FEDORA, KEPT_BY_HAND, listed

from ._mirrors import direct_env

SCRIPT = "scripts/install/dnf-mirrors.sh"
MASTER = "https://master.invalid/pub/fedora/linux"
SECOND = "https://second.invalid/fedora"
MIRRORS = f"{MASTER}/ {SECOND}"
TEMPLATE = "http://download.example/pub/fedora/linux"
METALINK = "https://mirrors.fedoraproject.org/metalink"
SIGNED = """repo_gpgcheck=0
gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-$releasever-$basearch
"""
FEDORA_REPO = f"""[fedora]
name=Fedora $releasever - $basearch
#baseurl={TEMPLATE}/releases/$releasever/Everything/$basearch/os/
metalink={METALINK}?repo=fedora-$releasever&arch=$basearch
enabled=1
{SIGNED}
[fedora-source]
name=Fedora $releasever - Source
#baseurl={TEMPLATE}/releases/$releasever/Everything/source/tree/
metalink={METALINK}?repo=fedora-source-$releasever&arch=$basearch
enabled=0
{SIGNED}"""
UPDATES_REPO = f"""[updates]
name=Fedora $releasever - $basearch - Updates
#baseurl={TEMPLATE}/updates/$releasever/Everything/$basearch/
metalink={METALINK}?repo=updates-released-f$releasever&arch=$basearch
enabled=1
{SIGNED}"""
CISCO_REPO = f"""[fedora-cisco-openh264]
name=Fedora $releasever openh264 (From Cisco) - $basearch
metalink={METALINK}?repo=fedora-cisco-openh264-$releasever&arch=$basearch
enabled=1
skip_if_unavailable=True
{SIGNED}"""
CENTOS_REPO = """[baseos]
name=CentOS Stream $releasever - BaseOS
metalink=https://mirrors.centos.org/metalink?repo=centos-baseos-10-stream&arch=$basearch
gpgcheck=1
"""


class TestDnfMirrors(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.etc = Path(scratch.name) / "etc"
        self.repos = self.etc / "yum.repos.d"
        self.repos.mkdir(parents=True)
        (self.etc / "dnf").mkdir()
        (self.etc / "dnf/dnf.conf").write_text("[main]\n", encoding="utf-8")
        self.script = Path(scratch.name) / "dnf-mirrors.sh"
        body = read_text(str(PROJECT_ROOT / SCRIPT))
        self.script.write_text(body.replace("/etc/", f"{self.etc}/"), encoding="utf-8")

    def _system(self, name: str, **repos: str) -> None:
        (self.etc / "os-release").write_text(f"ID={name}\n", encoding="utf-8")
        for repo, text in repos.items():
            (self.repos / f"{repo}.repo").write_text(text, encoding="utf-8")

    def _run(self, mirrors: str) -> int:
        env = direct_env(**{FEDORA: mirrors})
        env.pop("BASH_ENV", None)
        return subprocess.run(
            ["bash", str(self.script)],
            env=env,
            check=False,
            capture_output=True,
            timeout=30,
        ).returncode

    def _sources(self, repo: str) -> dict[str, dict[str, str]]:
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(self.repos / f"{repo}.repo", encoding="utf-8")
        return {name: dict(parser[name]) for name in parser.sections()}

    def test_fedora_asks_the_second_mirror_when_the_first_one_fails(self) -> None:
        self._system("fedora", fedora=FEDORA_REPO, updates=UPDATES_REPO)
        self.assertEqual(self._run(MIRRORS), 0)
        found = {**self._sources("fedora"), **self._sources("updates")}
        for name, path in (
            ("fedora", "releases/$releasever/Everything/$basearch/os/"),
            ("fedora-source", "releases/$releasever/Everything/source/tree/"),
            ("updates", "updates/$releasever/Everything/$basearch/"),
        ):
            with self.subTest(repo=name):
                self.assertNotIn("metalink", found[name])
                self.assertEqual(
                    found[name]["baseurl"].split(),
                    [f"{MASTER}/{path}", f"{SECOND}/{path}"],
                )

    def test_nothing_but_the_source_changes_so_signatures_stay_checked(self) -> None:
        self._system("fedora", fedora=FEDORA_REPO)
        before = self._sources("fedora")
        self.assertEqual(self._run(MIRRORS), 0)
        after = self._sources("fedora")
        for name, options in before.items():
            with self.subTest(repo=name):
                options.pop("metalink")
                after[name].pop("baseurl")
                self.assertEqual(after[name], options)
                self.assertEqual(after[name]["gpgcheck"], "1")

    def test_a_second_run_changes_no_source(self) -> None:
        self._system("fedora", fedora=FEDORA_REPO)
        self.assertEqual(self._run(MIRRORS), 0)
        once = self._sources("fedora")
        self.assertEqual(self._run(MIRRORS), 0)
        self.assertEqual(self._sources("fedora"), once)

    def test_a_source_without_an_own_address_keeps_its_metalink(self) -> None:
        self._system("fedora", cisco=CISCO_REPO)
        before = self._sources("cisco")
        self.assertEqual(self._run(MIRRORS), 0)
        self.assertEqual(self._sources("cisco"), before)

    def test_an_image_that_would_keep_one_source_is_not_built(self) -> None:
        self._system("fedora", fedora=FEDORA_REPO.replace("#baseurl=", "#"))
        self.assertNotEqual(self._run(MIRRORS), 0)

    def test_a_mirror_without_https_is_refused(self) -> None:
        self._system("fedora", fedora=FEDORA_REPO)
        before = self._sources("fedora")
        self.assertNotEqual(self._run(f"{MASTER} http://second.invalid/fedora"), 0)
        self.assertEqual(self._sources("fedora"), before)

    def test_fedora_without_mirrors_is_refused(self) -> None:
        self._system("fedora", fedora=FEDORA_REPO)
        self.assertNotEqual(self._run(""), 0)

    def test_centos_keeps_its_own_source_and_needs_no_fedora_mirror(self) -> None:
        self._system("centos", centos=CENTOS_REPO)
        self.assertEqual(self._run(""), 0)
        self.assertEqual(
            self._sources("centos")["baseos"]["baseurl"],
            "https://mirror.stream.centos.org/10-stream/BaseOS/$basearch/os/",
        )

    def test_the_listed_mirrors_are_two_hosts_the_script_accepts(self) -> None:
        mirrors = [m.url for m in listed(PROJECT_ROOT / KEPT_BY_HAND[FEDORA])]
        self.assertGreaterEqual(len({urlsplit(url).hostname for url in mirrors}), 2)
        self._system("fedora", fedora=FEDORA_REPO)
        self.assertEqual(self._run(" ".join(mirrors)), 0)


if __name__ == "__main__":
    unittest.main()
