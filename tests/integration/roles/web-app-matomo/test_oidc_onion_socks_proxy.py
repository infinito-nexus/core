from __future__ import annotations

import configparser
import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-matomo.test_oidc_onion_socks_proxy"
)
DOCKERFILE = _unit.DOCKERFILE
_dockerfile_args = _unit._dockerfile_args


def _release_config() -> configparser.ConfigParser:
    """
    Returns:
        The config file the Dockerfile's RUN instruction writes into the
        release, run with sh on an empty release directory.
    """
    run = next(
        line.removeprefix("RUN ")
        for line in read_text(str(DOCKERFILE)).splitlines()
        if line.startswith("RUN ") and "common.config.ini.php" in line
    )
    parser = configparser.ConfigParser()
    with tempfile.TemporaryDirectory() as release:
        (Path(release) / "config").mkdir()
        subprocess.run(
            ["sh", "-c", run],
            env={"PATH": os.environ["PATH"], "MATOMO_RELEASE_DIR": release},
            check=True,
            timeout=30,
        )
        parser.read_string(
            read_text(str(Path(release) / "config" / "common.config.ini.php"))
        )
    return parser


class TestMatomoMakesNoUpdateCallThroughTor(unittest.TestCase):
    def test_the_release_disables_the_update_check(self):
        self.assertEqual(
            _release_config()["General"]["enable_auto_update"],
            "0",
            "UpdateCheck calls api.matomo.org through the env proxy with a 5 s "
            "timeout and retries on every request after a failure, which stalls "
            "each installer page behind a Tor without exits",
        )
        self.assertIn("MATOMO_RELEASE_DIR", _dockerfile_args())


if __name__ == "__main__":
    unittest.main()
