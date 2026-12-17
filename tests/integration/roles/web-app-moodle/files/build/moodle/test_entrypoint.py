import grp
import os
import pwd
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

ENTRYPOINT = PROJECT_ROOT / "roles/web-app-moodle/files/build/moodle/entrypoint.sh"

COMMAND_STUB = '#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "${STUB_COMMAND_LOG}"\n'
REFUSING_STUB = (
    '#!/usr/bin/env bash\necho "$(basename "$0") must not run at start" >&2\nexit 1\n'
)
LOGGING_STUB = (
    '#!/usr/bin/env bash\nprintf "%s\\n" "$@" >> "${STUB_ATTRIBUTE_LOG}"\nexit 0\n'
)


class TestMoodleEntrypoint(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.command_log = self.root / "command.log"
        self.attribute_log = self.root / "attribute.log"
        self.stub("php-fpm", COMMAND_STUB)
        self.env = {
            **os.environ,
            "PATH": f"{self.bin_dir}{os.pathsep}{os.environ['PATH']}",
            "MOODLE_DATA_DIR": str(self.data),
            "MOODLE_LOCAL_CACHE_DIR": str(self.root / "localcache"),
            "MOODLE_RUNTIME_USER": pwd.getpwuid(os.getuid()).pw_name,
            "STUB_COMMAND_LOG": str(self.command_log),
            "STUB_ATTRIBUTE_LOG": str(self.attribute_log),
        }

    def stub(self, name, body):
        path = self.bin_dir / name
        path.write_text(body)
        path.chmod(0o755)

    def start(self):
        return subprocess.run(
            ["bash", str(ENTRYPOINT), "php-fpm", "--nodaemonize"],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def logged(self, path):
        if not path.exists():
            return []
        return path.read_text().splitlines()  # nocheck: cache-read  the stubs append to this tempdir log while the test runs

    def test_the_start_copies_no_tree_and_takes_no_lock(self):
        for name in ("cp", "tar", "flock", "mv", "rsync"):
            self.stub(name, REFUSING_STUB)
        done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.logged(self.command_log), ["--nodaemonize"])

    def test_the_start_prepares_the_data_and_cache_dirs(self):
        done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.data.is_dir())
        self.assertTrue((self.root / "localcache").is_dir())

    @unittest.skipUnless(
        grp.getgrgid(os.getgid()).gr_name == pwd.getpwuid(os.getuid()).pw_name,
        "the entrypoint names the runtime user's group after the user",
    )
    def test_a_data_tree_the_runtime_user_already_owns_is_not_rewritten(self):
        (self.data / "filedir/ab").mkdir(parents=True)
        (self.data / "filedir/ab/0123").write_text("content")
        self.stub("chown", LOGGING_STUB)
        done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            [
                line
                for line in self.logged(self.attribute_log)
                if str(self.data) in line
            ],
            [],
            "on an NFS data volume every chown is a round trip, so a start that "
            "rewrites an unchanged tree stalls the healthcheck again",
        )


if __name__ == "__main__":
    unittest.main()
