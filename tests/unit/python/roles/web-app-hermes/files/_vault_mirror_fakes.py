from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass

from utils.cache.files import PROJECT_ROOT

FILES = PROJECT_ROOT / "roles" / "web-app-hermes" / "files"
SOURCES = FILES / "python"
MANIFEST = FILES / "vault-mirror" / "plugin.yaml"
PASSWORD = "S3cret-Passw0rd-DO-NOT-LEAK"
SEED = "JBSWY3DPEHPK3PXP"
USER = "agent@example.org"
URL = "https://microblog.example.org"


def load(name: str, filename: str) -> object:
    """Args:
        name: the module name to register.
        filename: a file below ``files/python/``.

    Returns:
        The executed module.
    """
    spec = importlib.util.spec_from_file_location(name, SOURCES / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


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


def entry(otp: str | None, user: str, url: str) -> dict:
    """Args:
        otp: the TOTP seed, or None.
        user: the entry's user name.
        url: the entry's URL.

    Returns:
        A ``FakeVault`` entry with ``PASSWORD``.
    """
    return {"fields": {"UserName": user, "URL": url}, "password": PASSWORD, "otp": otp}
