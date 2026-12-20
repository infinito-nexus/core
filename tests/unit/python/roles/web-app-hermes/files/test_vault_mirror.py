from __future__ import annotations

import ast
import json
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml

from ._vault_mirror_fakes import (
    MANIFEST,
    PASSWORD,
    SEED,
    SOURCES,
    URL,
    USER,
    FakeStore,
    FakeVault,
    entry,
    load,
)

PLUGIN_MODULE = load("vault_mirror_under_test", "vault_mirror.py")


class TestTool(unittest.TestCase):
    def _call(self, args: dict, vault: FakeVault | None = None) -> str:
        vault = vault or FakeVault({"A/x": entry(SEED, USER, URL)})
        store = FakeStore()
        return PLUGIN_MODULE.handle(args, lambda: vault, lambda: store)

    def test_answers_never_carry_the_password_or_the_seed(self) -> None:
        for args in (
            {"action": "sync", "entry": "A/x"},
            {
                "action": "register",
                "entry": "A/new",
                "username": USER,
                "url": "https://webmail.example.org",
                "length": 32,
            },
        ):
            with self.subTest(action=args["action"]):
                answer = self._call(args)
                self.assertNotIn(PASSWORD, answer)
                self.assertNotIn(SEED, answer)
                self.assertNotIn("error", json.loads(answer))

    def test_an_error_is_an_answer_without_secrets(self) -> None:
        answer = self._call({"action": "sync", "entry": "Missing/entry"})
        self.assertIn("error", json.loads(answer))
        self.assertNotIn(PASSWORD, answer)

    def test_register_without_length_adds_nothing(self) -> None:
        vault = FakeVault({})
        args = {
            "action": "register",
            "entry": "A/new",
            "username": USER,
            "url": "https://webmail.example.org",
        }
        answer = json.loads(self._call(args, vault))
        self.assertIn("length", answer["error"])
        self.assertEqual([], vault.added)

    def test_an_unknown_action_is_refused(self) -> None:
        self.assertIn("error", json.loads(self._call({"action": "show", "entry": "A/x"})))

    def test_the_schema_takes_no_secret(self) -> None:
        props = PLUGIN_MODULE.SCHEMA["parameters"]["properties"]
        self.assertFalse({"password", "secret", "otp", "seed"} & set(props))


class TestPlugin(unittest.TestCase):
    def test_it_registers_the_tool_its_manifest_names(self) -> None:
        manifest = load_yaml(str(MANIFEST))
        registered: list[dict] = []

        class Ctx:
            def register_tool(self, **kwargs: object) -> None:
                registered.append(kwargs)

        PLUGIN_MODULE.register(Ctx())
        self.assertEqual(MANIFEST.parent.name, manifest["name"])
        self.assertEqual([PLUGIN_MODULE.TOOL_NAME], [tool["name"] for tool in registered])
        self.assertIs(PLUGIN_MODULE.handle, registered[0]["handler"])

    def test_the_sources_neither_print_nor_log(self) -> None:
        for name in ("vault_mirror.py", "browser_sync.py"):
            with self.subTest(source=name):
                tree = ast.parse(read_text(str(SOURCES / name)))
                printed = [
                    node
                    for node in ast.walk(tree)
                    if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print"
                ]
                logging = [
                    alias.name
                    for node in ast.walk(tree)
                    if isinstance(node, (ast.Import, ast.ImportFrom))
                    for alias in node.names
                    if alias.name.split(".")[0] == "logging"
                ]
                self.assertEqual(([], []), (printed, logging))


if __name__ == "__main__":
    unittest.main()
