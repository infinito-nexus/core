from __future__ import annotations

import importlib.util
import posixpath
import re
import sys
import types
import unittest
from unittest.mock import patch

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-app-openwebui"
SCRIPT_PATH = ROLE / "files/python/sitecustomize.py"
ONION = "auth.example2345example2345example2345example2345example234.onion"
PINNED = {ONION: "10.0.0.2"}


def fake_aiohttp() -> dict[str, types.ModuleType]:
    """Returns:
    the modules ``aiohttp``, ``aiohttp.resolver`` and ``aiohttp.connector``,
    whose c-ares resolver refuses ``.onion`` names and whose threaded
    resolver reads the ``extra_hosts`` pin the way glibc does.
    """
    resolver = types.ModuleType("aiohttp.resolver")

    class AsyncResolver:
        def resolve(self, host: str) -> str:
            if host.endswith(".onion"):
                raise OSError("Domain name not found")
            return PINNED[host]

    class ThreadedResolver:
        def resolve(self, host: str) -> str:
            return PINNED[host]

    resolver.AsyncResolver = AsyncResolver
    resolver.ThreadedResolver = ThreadedResolver
    resolver.DefaultResolver = AsyncResolver

    connector = types.ModuleType("aiohttp.connector")
    connector.DefaultResolver = AsyncResolver

    class TCPConnector:
        def __init__(self) -> None:
            self.resolver = connector.DefaultResolver()

    connector.TCPConnector = TCPConnector

    package = types.ModuleType("aiohttp")
    package.__path__ = []
    package.resolver = resolver
    package.connector = connector
    package.DefaultResolver = AsyncResolver
    package.TCPConnector = TCPConnector
    return {
        "aiohttp": package,
        "aiohttp.resolver": resolver,
        "aiohttp.connector": connector,
    }


def start_interpreter() -> types.ModuleType:
    """Returns:
    the aiohttp package as Open WebUI sees it after the hook ran.
    """
    modules = fake_aiohttp()
    with patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location("sitecustomize", SCRIPT_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return modules["aiohttp"]


class TestSitecustomize(unittest.TestCase):
    def test_a_new_connector_resolves_the_pinned_onion_issuer(self) -> None:
        aiohttp = start_interpreter()
        self.assertEqual(aiohttp.TCPConnector().resolver.resolve(ONION), "10.0.0.2")

    def test_every_default_names_the_threaded_resolver(self) -> None:
        aiohttp = start_interpreter()
        threaded = aiohttp.resolver.ThreadedResolver
        self.assertIs(aiohttp.DefaultResolver, threaded)
        self.assertIs(aiohttp.resolver.DefaultResolver, threaded)
        self.assertIs(aiohttp.connector.DefaultResolver, threaded)


class TestTheInterpreterImportsTheHook(unittest.TestCase):
    def test_pythonpath_names_the_directory_the_hook_is_mounted_in(self) -> None:
        volume = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_VOLUMES)))[
            "openwebui_sitecustomize"
        ]
        targets = [
            mount["target"]
            for mount in volume["mounts"]
            if mount["service"] == "openwebui" and "when" not in mount
        ]
        self.assertEqual(len(targets), 1)
        self.assertEqual(posixpath.basename(targets[0]), "sitecustomize.py")
        env = read_text(str(ROLE / "templates/env.j2"))
        paths = re.findall(r"^PYTHONPATH=(.*)$", env, re.MULTILINE)
        self.assertEqual(paths, [posixpath.dirname(targets[0])])


if __name__ == "__main__":
    unittest.main()
