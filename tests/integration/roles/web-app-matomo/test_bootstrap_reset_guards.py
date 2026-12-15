import importlib
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-matomo.test_bootstrap_reset_guards"
)
INSTALL_PATH = _unit.INSTALL_PATH
_tasks = _unit._tasks
CONTAINER_STUB = Path(__file__).parent / "fixtures" / "container.sh"


def _probe(task: dict, config: str | None) -> subprocess.CompletedProcess:
    """
    Args:
        task: the install state probe.
        config: the content of Matomo's config file, None when it is missing.

    Returns:
        The finished probe, its ``container exec`` run locally by a stub.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["quote"] = shlex.quote
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "container").symlink_to(CONTAINER_STUB)
        path = root / "config.ini.php"
        if config is not None:
            path.write_text(config)
        command = environment.from_string(task["ansible.builtin.shell"]).render(
            MATOMO_LOCAL_CID="matomo", MATOMO_CONFIG=str(path)
        )
        return subprocess.run(
            ["sh", "-c", command],
            env={"PATH": f"{root}{os.pathsep}{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )


class TestInstallStateProbe(unittest.TestCase):
    def setUp(self):
        self.probe = _tasks(INSTALL_PATH)[0]

    def test_the_probe_reports_a_marker_rather_than_an_exit_code(self):
        for config, marker in (
            (None, "fresh"),
            ("[General]\n", "fresh"),
            ("[database]\nhost = db\n", "installed"),
        ):
            with self.subTest(config=config):
                done = _probe(self.probe, config)
                self.assertEqual(
                    (done.returncode, done.stdout.strip()), (0, marker), done.stderr
                )


if __name__ == "__main__":
    unittest.main()
