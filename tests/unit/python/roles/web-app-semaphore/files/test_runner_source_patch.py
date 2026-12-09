from __future__ import annotations

import os
import re
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

BUILD = PROJECT_ROOT / "roles/web-app-semaphore/files/shell/runner/build.sh"
PINNED = Path(__file__).resolve().parent / "fixtures" / "newhttpclient-v2.20.24.go.txt"
TARGET = "services/runners/job_pool.go"
TOP = "semaphore-2.20.24"
FIELD = re.compile(r"^\s*(\w+):\s*(.+?),\s*$")


def _tarball(root: Path, source: str) -> Path:
    member = root / TOP / TARGET
    member.parent.mkdir(parents=True)
    member.write_text(source, encoding="utf-8")
    tarball = root / "src.tar.gz"
    with tarfile.open(tarball, "w:gz") as archive:
        archive.add(root / TOP, arcname=TOP)
    return tarball


def _build(tarball: Path, dest: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(BUILD), "semaphore", str(tarball), str(dest)],
        env={**os.environ, "INFINITO_SRC_DIR": str(PROJECT_ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )


def _transport(source: str) -> dict[str, str]:
    """Args:
        source: Go source holding newHTTPClient.

    Returns:
        The fields of its http.Transport literal, name to value.
    """
    lines = source.splitlines()
    start = next(i for i, line in enumerate(lines) if "&http.Transport{" in line)
    fields = {}
    for line in lines[start + 1 :]:
        if line.strip() == "},":
            break
        match = FIELD.match(line)
        if match:
            fields[match.group(1)] = match.group(2)
    return fields


class TestRunnerSourcePatch(unittest.TestCase):
    def setUp(self) -> None:
        self.pinned = read_text(str(PINNED))

    def test_the_built_runner_client_reads_the_proxy_environment(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            result = _build(_tarball(root, self.pinned), root / "src")
            self.assertEqual(result.returncode, 0, result.stderr)
            built = root / "src" / TARGET
            patched = built.read_text(encoding="utf-8")  # nocheck: cache-read - tempdir
        transport = _transport(patched)
        self.assertEqual(transport.get("Proxy"), "http.ProxyFromEnvironment")
        self.assertEqual(
            {k: v for k, v in transport.items() if k != "Proxy"},
            _transport(self.pinned),
        )

    def test_the_pinned_source_has_no_proxy_without_the_patch(self) -> None:
        self.assertNotIn("Proxy", _transport(self.pinned))

    def test_a_source_the_patch_no_longer_fits_fails_the_build_step(self) -> None:
        released = self.pinned.replace(
            "\t\tTransport: &http.Transport{\n",
            "\t\tTransport: &http.Transport{\n\t\t\tProxy:                 http.ProxyFromEnvironment,\n",
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            result = _build(_tarball(root, released), root / "src")
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
