from __future__ import annotations

import ast
import importlib.util
import json
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

import yaml

PLUGIN = (
    Path(__file__).resolve().parents[6]
    / "roles"
    / "web-app-hermes"
    / "files"
    / "vault-mirror"
)
PASSWORD = "S3cret-Passw0rd-DO-NOT-LEAK"
SEED = "JBSWY3DPEHPK3PXP"
USER = "agent@example.org"
URL = "https://microblog.example.org"


def _load(name: str, filename: str) -> object:
    spec = importlib.util.spec_from_file_location(name, PLUGIN / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


SYNC = _load("vault_mirror_sync_under_test", "browser_sync.py")
PLUGIN_MODULE = _load("vault_mirror_under_test", "__init__.py")


@dataclass
class Meta:
    id: str
    label: str
    origin: str
    has_otp: bool


class FakeVault:
    def __init__(self, entries: dict | None = None) -> None:
        self.entries = entries or {}
        self.added: list[tuple[str, int]] = []

    def show(self, entry: str) -> dict:
        return dict(self.entries[entry]["fields"])

    def secret(self, entry: str) -> str:
        return self.entries[entry]["password"]

    def _read(self, *args: str) -> str:
        entry = self.entries[args[-1]]
        if "otp" not in args or not entry.get("otp"):
            raise RuntimeError("no otp")
        return entry["otp"] + "\n"

    def add(self, entry: str, username: str, url: str, length: int) -> None:
        self.added.append((entry, length))
        self.entries[entry] = {
            "fields": {"UserName": username, "URL": url},
            "password": PASSWORD,
        }


class FakeStore:
    def __init__(self) -> None:
        self.items: dict[str, dict] = {}

    def list_items(self) -> list[Meta]:
        return [
            Meta(key, row["label"], row["origin"], "otp_secret" in row["secret"])
            for key, row in self.items.items()
        ]

    def add_item(self, kind: str, label: str, secret: dict, origin: str) -> Meta:
        item_id = f"vault_{len(self.items) + 1}"
        self.items[item_id] = {
            "kind": kind,
            "label": label,
            "secret": dict(secret),
            "origin": origin,
        }
        return Meta(item_id, label, origin, "otp_secret" in secret)

    def remove_item(self, item_id: str) -> bool:
        return self.items.pop(item_id, None) is not None


def _entry(otp: str | None, user: str, url: str) -> dict:
    return {"fields": {"UserName": user, "URL": url}, "password": PASSWORD, "otp": otp}


class TestMirror(unittest.TestCase):
    def test_sync_adds_the_login_with_its_exact_origin_and_otp(self) -> None:
        vault = FakeVault({"Accounts/microblog": _entry(SEED, USER, URL)})
        store = FakeStore()
        out = SYNC.mirror(vault, "Accounts/microblog", lambda: store)
        self.assertEqual("added", out["result"])
        stored = store.items[out["handle"]]
        self.assertEqual(URL, stored["origin"])
        self.assertEqual("email", stored["secret"]["identifier_type"])
        self.assertEqual(SEED, stored["secret"]["otp_secret"])
        self.assertTrue(out["has_otp"])

    def test_a_second_sync_updates_the_one_item(self) -> None:
        vault = FakeVault({"A/x": _entry(None, USER, URL)})
        store = FakeStore()
        first = SYNC.mirror(vault, "A/x", lambda: store)
        second = SYNC.mirror(vault, "A/x", lambda: store)
        self.assertEqual(("added", "updated"), (first["result"], second["result"]))
        self.assertEqual(1, len(store.items))

    def test_a_name_without_at_is_a_username(self) -> None:
        vault = FakeVault({"A/x": _entry(None, "agent", URL)})
        store = FakeStore()
        out = SYNC.mirror(vault, "A/x", lambda: store)
        self.assertEqual("username", store.items[out["handle"]]["secret"]["identifier_type"])

    def test_an_entry_without_url_is_refused(self) -> None:
        vault = FakeVault({"A/x": _entry(None, USER, "")})
        with self.assertRaises(ValueError):
            SYNC.mirror(vault, "A/x", FakeStore)

    def test_register_generates_stores_and_mirrors(self) -> None:
        vault = FakeVault()
        store = FakeStore()
        account = SYNC.Account(USER, "https://pictures.example.org", 40)
        out = SYNC.register(vault, "Accounts/pictures", account, lambda: store)
        self.assertEqual([("Accounts/pictures", 40)], vault.added)
        self.assertEqual("https://pictures.example.org", out["origin"])

    def test_a_hermes_without_browser_vault_gets_a_clear_error(self) -> None:
        def missing() -> object:
            raise ImportError("agent.vault_store")

        with self.assertRaises(ValueError) as caught:
            SYNC.mirror(FakeVault({"A/x": _entry(None, USER, URL)}), "A/x", missing)
        self.assertIn("1.0", str(caught.exception))


class TestTool(unittest.TestCase):
    def _call(self, args: dict, vault: FakeVault | None = None) -> str:
        vault = vault or FakeVault({"A/x": _entry(SEED, USER, URL)})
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
        manifest = yaml.safe_load((PLUGIN / "plugin.yaml").read_text(encoding="utf-8"))
        registered: list[dict] = []

        class Ctx:
            def register_tool(self, **kwargs: object) -> None:
                registered.append(kwargs)

        PLUGIN_MODULE.register(Ctx())
        self.assertEqual(PLUGIN.name, manifest["name"])
        self.assertEqual([PLUGIN_MODULE.TOOL_NAME], [tool["name"] for tool in registered])
        self.assertIs(PLUGIN_MODULE.handle, registered[0]["handler"])

    def test_the_sources_neither_print_nor_log(self) -> None:
        for name in ("__init__.py", "browser_sync.py"):
            with self.subTest(source=name):
                tree = ast.parse((PLUGIN / name).read_text(encoding="utf-8"))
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
