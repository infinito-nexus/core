import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

from .._plugin_install import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    STUBS,
)

SCRIPT = PROJECT_ROOT / "roles/web-app-moodle/files/build/install/moodle/permissions.sh"


class TestPermissions(unittest.TestCase):
    def test_the_web_server_reads_the_code_and_only_it_reads_the_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "chown").symlink_to(STUBS / "record.sh")
            code = root / "moodle code"
            config = code / "config.php"
            closed, open_to_all = code / "lib dir", code / "lib dir" / "setup.php"
            closed.mkdir(parents=True)
            config.touch()
            open_to_all.touch()
            closed.chmod(0o700)
            open_to_all.chmod(0o666)
            data = root / "moodledata"
            log = root / "calls.log"
            done = subprocess.run(
                ["bash", str(SCRIPT)],
                env={
                    **os.environ,
                    "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                    "STUB_LOG": str(log),
                    "MOODLE_CODE_DIR": str(code),
                    "MOODLE_DATA_DIR": str(data),
                    "MOODLE_RUNTIME_USER": "moodle",
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            modes = [
                stat.S_IMODE(path.stat().st_mode)
                for path in (closed, open_to_all, config)
            ]
            self.assertEqual(modes, [0o755, 0o644, 0o640])
            calls = log.read_text().splitlines()  # nocheck: cache-read tempdir
            self.assertEqual(
                calls[-2:],
                [f"chown root:moodle {config}", f"chown moodle:moodle {data}"],
            )
            self.assertTrue(data.is_dir())


if __name__ == "__main__":
    unittest.main()
