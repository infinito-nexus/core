import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-matrix/files/flavor/ansible/runner/bootstrap.sh"
PROGRAM_STUB = Path(__file__).parent / "fixtures" / "program.sh"
PROGRAMS = ("python3", "ansible-galaxy", "ansible-playbook", "systemctl", "sleep")


class TestBootstrap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.script = read_text(str(SCRIPT))
        for path, name in (
            ("/var/lib/matrix-mdad", "state"),
            ("/etc/systemd/system", "units"),
            ("/opt/ansible/bin", "bin"),
            ("cd /mdad", "mdad"),
        ):
            self.assertIn(path, self.script)
            self.script = self.script.replace(
                path, path.replace(path.removeprefix("cd "), str(root / name))
            )
        for name in ("units", "bin", "mdad/roles/galaxy"):
            (root / name).mkdir(parents=True)
        for name in PROGRAMS:
            (root / "bin" / name).symlink_to(PROGRAM_STUB)
        self.marker = root / "state" / "bootstrap.done"
        self.unit = root / "units" / "matrix-synapse.service"
        self.requirements = root / "mdad" / "requirements.yml"
        self.requirements.write_text("- src: docker\n")
        self.roles = root / "mdad" / "roles" / "galaxy"
        self.log = root / "calls.log"

    def boot(self, failures):
        """Args: failures: first calls that fail. Returns: exit code and called programs."""
        self.log.write_text("")
        done = subprocess.run(
            ["bash", "-c", self.script],
            env={
                **os.environ,
                "MATRIX_MDAD_PLAYBOOK_TAGS": "setup-all,start",
                "STUB_LOG": str(self.log),
                "STUB_FAILURES": failures,
                "STUB_UNIT": str(self.unit),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls = self.log.read_text().split()  # nocheck: cache-read tempdir
        return done.returncode, calls

    def test_a_finished_bootstrap_is_not_repeated(self):
        self.assertEqual(
            self.boot(failures=""),
            (0, ["python3", "ansible-galaxy", "ansible-playbook"]),
        )
        self.assertEqual(self.boot(failures=""), (0, []))

    def test_a_failed_playbook_runs_again_on_a_stopped_synapse(self):
        self.unit.touch()
        code, _calls = self.boot(failures="ansible-playbook=1")
        self.assertNotEqual(code, 0)
        self.assertFalse(self.marker.exists())
        self.assertEqual(
            self.boot(failures=""), (0, ["python3", "systemctl", "ansible-playbook"])
        )

    def test_a_marker_without_synapse_does_not_count(self):
        self.boot(failures="")
        self.unit.unlink()
        code, calls = self.boot(failures="")
        self.assertEqual((code, calls[-1:]), (0, ["ansible-playbook"]))

    def test_new_requirements_replace_the_installed_roles(self):
        self.boot(failures="")
        self.marker.unlink()
        (self.roles / "dropped").touch()
        self.requirements.write_text("- src: docker\n  version: 2\n")
        self.assertIn("ansible-galaxy", self.boot(failures="")[1])
        self.assertFalse((self.roles / "dropped").exists())
        played = (self.roles / "installed").read_text()  # nocheck: cache-read tempdir
        self.assertIn("version: 2", played)

    def test_roles_that_arrive_on_a_later_try_are_played(self):
        code, calls = self.boot(failures="ansible-galaxy=3")
        self.assertEqual(code, 0)
        self.assertEqual(calls.count("ansible-galaxy"), 4)
        self.assertEqual(calls[-1], "ansible-playbook")

    def test_missing_roles_stop_the_playbook_and_are_fetched_on_the_next_boot(self):
        code, calls = self.boot(failures="ansible-galaxy=99")
        self.assertNotEqual(code, 0)
        self.assertNotIn("ansible-playbook", calls)
        self.assertIn("ansible-galaxy", self.boot(failures="")[1])

    def test_a_python_that_never_works_stops_before_anything_is_installed(self):
        code, calls = self.boot(failures="python3=99")
        self.assertNotEqual(code, 0)
        self.assertEqual(set(calls), {"python3", "sleep"})


if __name__ == "__main__":
    unittest.main()
