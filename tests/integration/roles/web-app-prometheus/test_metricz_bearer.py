from __future__ import annotations

import importlib
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-prometheus.test_metricz_bearer"
)
_federate = importlib.import_module(
    "tests.unit.python.roles.web-app-prometheus.test_federate_conf"
)
STUB_DIGEST = "ab" * 32
render = _federate.render

METRICZ = _unit.ROLE / "files/nginx/metricz.conf"
HARNESS = Path(__file__).parent / "fixtures" / "access-harness.lua"


def access_block(text):
    """Args:
    text: an nginx location holding one ``access_by_lua_block``.

    Returns:
        The Lua source of that block.
    """
    found = re.search(
        r"access_by_lua_block \{\n(?P<lua>.*?)\n    \}\n", text, re.DOTALL
    )
    assert found is not None, text
    return found["lua"]


def run_access(lua, header, digest):
    """Args:
    lua: the Lua source of an ``access_by_lua_block``.
    header: the ``Authorization`` header the caller sends, empty for none.
    digest: ``$metricz_bearer_sha256`` of the vhost.

    Returns:
        ``passed`` when the block lets the request through, else the status
        it ends the request with. ``resty.sha256`` is stubbed as the
        identity, so ``digest`` stands for the bearer's own hash.
    """
    with tempfile.TemporaryDirectory() as scratch:
        block = Path(scratch, "block.lua")
        block.write_text(lua, encoding="utf-8")
        result = subprocess.run(
            ["luajit", str(HARNESS), str(block), header, digest],
            capture_output=True,
            text=True,
            check=True,
        )
    return result.stdout.strip()


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the access blocks")
class MetriczBearerRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.lua = access_block(read_text(str(METRICZ)))

    def test_an_outside_request_without_a_bearer_gets_401(self):
        self.assertEqual(run_access(self.lua, "", STUB_DIGEST), "401")

    def test_a_wrong_bearer_gets_401(self):
        self.assertEqual(run_access(self.lua, f"Bearer {'x' * 64}", STUB_DIGEST), "401")
        self.assertEqual(
            run_access(self.lua, f"Basic {STUB_DIGEST}", STUB_DIGEST), "401"
        )

    def test_the_scrape_bearer_passes(self):
        self.assertEqual(
            run_access(self.lua, f"Bearer {STUB_DIGEST}", STUB_DIGEST), "passed"
        )

    def test_a_vhost_without_a_digest_refuses_everyone(self):
        self.assertEqual(run_access(self.lua, "Bearer ", ""), "401")
        self.assertEqual(run_access(self.lua, f"Bearer {STUB_DIGEST}", ""), "401")


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the access blocks")
class FederateBearerRuntimeTests(unittest.TestCase):
    def federate_lua(self, digest_file):
        lua = access_block(render())
        return lua.replace("/etc/nginx/conf.d/federate.sha256", str(digest_file))

    def test_a_missing_digest_file_refuses_every_bearer(self):
        with tempfile.TemporaryDirectory() as scratch:
            lua = self.federate_lua(Path(scratch, "federate.sha256"))
            self.assertEqual(run_access(lua, f"Bearer {STUB_DIGEST}", ""), "401")

    def test_only_the_bearer_of_the_digest_file_passes(self):
        with tempfile.TemporaryDirectory() as scratch:
            digest = Path(scratch, "federate.sha256")
            other = "cd" * 32
            digest.write_text(
                f"target {STUB_DIGEST}\nworker {other}\n", encoding="utf-8"
            )
            lua = self.federate_lua(digest)
            self.assertEqual(run_access(lua, f"Bearer {STUB_DIGEST}", ""), "passed")
            self.assertEqual(run_access(lua, f"Bearer {other}", ""), "passed")
            self.assertEqual(run_access(lua, f"Bearer {'x' * 64}", ""), "401")
            self.assertEqual(run_access(lua, "", ""), "401")
            digest.write_text(f"worker {other}\n", encoding="utf-8")
            self.assertEqual(run_access(lua, f"Bearer {STUB_DIGEST}", ""), "401")
            digest.write_text(f"{STUB_DIGEST}\n", encoding="utf-8")
            self.assertEqual(run_access(lua, f"Bearer {STUB_DIGEST}", ""), "401")


if __name__ == "__main__":
    unittest.main()
