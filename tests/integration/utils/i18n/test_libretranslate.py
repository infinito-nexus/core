import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.i18n.libretranslate import deploying


class TestParallelDeployIsRefused(unittest.TestCase):
    def test_a_live_router_pid_reports_a_deploy(self) -> None:
        root = Path(self._tmp.name)
        router = root / "scripts" / "deploy" / "main.sh"
        router.parent.mkdir(parents=True, exist_ok=True)
        router.write_text("echo started\nread -r _\n", encoding="utf-8")
        held = subprocess.Popen(
            ["bash", str(router)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        self.addCleanup(held.kill)
        self.addCleanup(held.stdout.close)
        self.assertEqual(
            held.stdout.readline(),
            b"started\n",
            "the router has to reach its first line before its command line is read; "
            "/proc/<pid>/cmdline is empty until the child execs, which it is for "
            "376 of 400 reads taken right after Popen returns",
        )

        self.assertTrue(deploying(self._root_holding(held.pid)))

    def _root_holding(self, pid: int) -> Path:
        root = Path(self._tmp.name)
        (root / "build").mkdir(exist_ok=True)
        (root / "build" / "deploy.pid").write_text(str(pid))
        return root

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)


if __name__ == "__main__":
    unittest.main()
