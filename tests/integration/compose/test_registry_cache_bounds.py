from __future__ import annotations

import importlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

_unit = importlib.import_module("tests.unit.python.compose.test_registry_cache_bounds")

IMAGE_CONF = _unit.IMAGE_CONF
IMAGE_IDLE = _unit.IMAGE_IDLE
UPSTREAM = _unit.UPSTREAM
DOTENV = _unit.DOTENV
WRAPPER = _unit.WRAPPER
_environment = _unit._environment
_PROXY_CACHE_PATH = re.compile(r"^proxy_cache_path\s+(?P<args>[^;]+);", re.MULTILINE)


def _start(
    dotenv: dict[str, str], image_entrypoint: str, wrapped: bool
) -> tuple[int, dict[str, str], str]:
    """Args:
        dotenv: the values `.env` holds.
        image_entrypoint: the text of the image's own entrypoint.
        wrapped: start it through the service entrypoint wrapper instead of directly.

    Returns:
        The exit code, the arguments of the ``proxy_cache_path`` line the start wrote, and its stderr.
    """
    with tempfile.TemporaryDirectory() as tmp:
        conf = Path(tmp) / "cache_max_size.conf"
        original = Path(tmp) / "entrypoint.sh"
        original.write_text(image_entrypoint.replace(IMAGE_CONF, str(conf)))
        command = (
            ["bash", str(WRAPPER), str(original)]
            if wrapped
            else ["bash", str(original)]
        )
        done = subprocess.run(
            command,
            env={"PATH": os.environ["PATH"], **_environment(dotenv)},
            capture_output=True,
            text=True,
            check=False,
        )
        written = read_text(str(conf)) if conf.exists() else ""
    match = _PROXY_CACHE_PATH.search(written)
    args = match.group("args").split() if match else []
    parsed = dict(token.split("=", 1) for token in args if "=" in token)
    return done.returncode, parsed, done.stderr


class TestRegistryCacheBounds(unittest.TestCase):
    def test_the_effective_nginx_cache_carries_the_cap_and_the_idle_window(
        self,
    ) -> None:
        code, args, _ = _start(DOTENV, UPSTREAM, True)
        self.assertEqual(code, 0)
        self.assertEqual([args.get("max_size"), args.get("inactive")], ["40g", "30d"])

    def test_both_bounds_follow_the_environment(self) -> None:
        dotenv = {
            **DOTENV,
            "INFINITO_CACHE_REGISTRY_MAX_SIZE": "12g",
            "INFINITO_CACHE_MAX_IDLE_DAYS": "7",
        }
        _, args, _ = _start(dotenv, UPSTREAM, True)
        self.assertEqual([args.get("max_size"), args.get("inactive")], ["12g", "7d"])

    def test_the_image_entrypoint_alone_keeps_its_sixty_days(self) -> None:
        _, args, _ = _start(DOTENV, UPSTREAM, False)
        self.assertEqual([args.get("max_size"), args.get("inactive")], ["40g", "60d"])

    def test_an_image_ignoring_the_idle_window_fails_before_nginx_starts(self) -> None:
        code, args, stderr = _start(
            DOTENV, UPSTREAM.replace(IMAGE_IDLE, "inactive=90d"), True
        )
        self.assertNotEqual(code, 0)
        self.assertEqual(args, {})
        self.assertIn("check the pinned image before bounding its cache", stderr)


if __name__ == "__main__":
    unittest.main()
