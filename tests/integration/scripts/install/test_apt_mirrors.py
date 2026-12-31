# covers: scripts/install/apt-mirrors.sh, scripts/github/mirrors/rank_apt.sh
"""A mirror that only crawls is not asked first, and stays as the fallback."""

from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

from ._mirrors import direct_env, serving

SCRIPT = "scripts/install/apt-mirrors.sh"
JOB_SCRIPT = "scripts/github/mirrors/rank_apt.sh"
SOURCES = """Types: deb
URIs: http://archive.ubuntu.com/ubuntu/
Suites: resolute

Types: deb
URIs: http://security.ubuntu.com/ubuntu/
Suites: resolute-security
"""


def _run(argv: list[str], **extra: str) -> str:
    return subprocess.run(
        argv,
        env=direct_env(**extra),
        check=True,
        capture_output=True,
        text=True,
        timeout=90,
    ).stdout


def _order(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")  # nocheck: cache-read  a scratch file
    rows = [line.split("\t") for line in text.splitlines()]
    assert [row[1] for row in rows] == [f"priority:{n + 1}" for n in range(len(rows))]
    return [row[0] for row in rows]


class TestAptMirrors(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        for name in ("etc/apt/sources.list.d", "etc/apt/apt.conf.d"):
            (self.root / name).mkdir(parents=True)
        for name in (SCRIPT, JOB_SCRIPT):
            target = self.root / name
            target.parent.mkdir(parents=True)
            body = read_text(str(PROJECT_ROOT / name))
            target.write_text(
                body.replace("/etc/apt", f"{self.root}/etc/apt").replace(
                    "/usr/local", f"{self.root}/usr/local"
                ),
                encoding="utf-8",
            )
        self.script = str(self.root / SCRIPT)

    def _ranked(self, mirrors: list[str]) -> list[str]:
        listed = self.root / "list"
        listed.write_text("\n".join(mirrors) + "\n", encoding="utf-8")
        _run(["bash", self.script, "rank", str(listed)])
        return _order(listed)

    def test_a_mirror_that_trickles_or_is_silent_goes_last(self) -> None:
        with serving() as at:
            ranked = self._ranked([f"{at}/silent/", f"{at}/slow/", f"{at}/fast/"])
        self.assertEqual(ranked, [f"{at}/fast/", f"{at}/slow/", f"{at}/silent/"])

    def test_the_declared_order_stays_when_no_mirror_answers(self) -> None:
        with serving() as at:
            declared = [f"{at}/gone-b/", f"{at}/gone-a/"]
            self.assertEqual(self._ranked(declared), declared)

    def test_every_update_of_the_image_measures_anew(self) -> None:
        sources = self.root / "etc/apt/sources.list.d/ubuntu.sources"
        sources.write_text(SOURCES, encoding="utf-8")
        listed = self.root / "etc/apt/ubuntu.mirrorlist"
        with serving() as at:
            slow, fast = f"{at}/slow/", f"{at}/fast/"
            _run(
                ["bash", self.script],
                INFINITO_APT_UBUNTU_MIRRORS=f"{slow} {fast}",
                INFINITO_APT_UBUNTU_PORTS_MIRRORS=f"{slow} {fast}",
            )
            self.assertEqual(_order(listed), [slow, fast])
            hook = re.search(
                r'Pre-Invoke \{ "([^"]+)"; \};',
                (
                    self.root / "etc/apt/apt.conf.d/80infinito-mirrors"
                ).read_text(  # nocheck: cache-read  a scratch file
                    encoding="utf-8"
                ),
            )
            _run(["sh", "-c", hook.group(1)])
        self.assertEqual(_order(listed), [fast, slow])
        used = sources.read_text(
            encoding="utf-8"
        )  # nocheck: cache-read  a scratch file
        self.assertEqual(used.count(f"URIs: mirror+file:{listed}"), 2)

    def test_a_job_starts_with_the_fastest_mirrors(self) -> None:
        exported = self.root / "github.env"
        with serving() as at:
            slow, fast = f"{at}/slow/", f"{at}/fast/"
            lists = self.root / "meta" / "mirrors"
            lists.mkdir(parents=True)
            (lists / "ubuntu.txt").write_text(f"{slow}\n{fast} DE\n", encoding="utf-8")
            (lists / "ubuntu-ports.txt").write_text(
                f"{fast}\n{slow} US\n", encoding="utf-8"
            )
            _run(["bash", str(self.root / JOB_SCRIPT)], GITHUB_ENV=str(exported))
        self.assertEqual(
            exported.read_text(encoding="utf-8"),  # nocheck: cache-read  a scratch file
            f"INFINITO_APT_UBUNTU_MIRRORS={fast} {slow}\n"
            f"INFINITO_APT_UBUNTU_PORTS_MIRRORS={fast} {slow}\n",
        )


if __name__ == "__main__":
    unittest.main()
