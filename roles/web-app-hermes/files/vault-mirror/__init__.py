from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

TOOL_NAME = "browser_vault_sync"
TOOLSET = "infinito_vault"
ACTIONS = ("sync", "register")
STORE_PATH = "INFINITO_VAULT_STORE"


def _load(name: str, path: Path) -> object:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _sync_module() -> object:
    return _load("vault_mirror_sync", Path(__file__).with_name("browser_sync.py"))


def _credential_store() -> object:
    path = os.environ.get(STORE_PATH) or str(
        Path(__file__).resolve().parent.parent / "infinito-vault" / "credential_store.py"
    )
    return _load("infinito_credential_store", Path(path))


def _request(args: dict) -> tuple[str, str]:
    action = args.get("action")
    entry = str(args.get("entry") or "")
    if action not in ACTIONS or not entry:
        raise ValueError(f"needs an action ({', '.join(ACTIONS)}) and an entry")
    return action, entry


def _vault(vault_factory) -> object:
    if vault_factory is not None:
        return vault_factory()
    store = _credential_store()
    return store.Vault(store.Settings(dict(os.environ)))


def _account(args: dict, sync: object) -> object:
    username = str(args.get("username") or "")
    url = str(args.get("url") or "")
    length = args.get("length")
    if not username or not url or length is None:
        raise ValueError("register needs a username, a url and a length (16 to 128)")
    return sync.Account(username, url, int(length))


def handle(args: dict, vault_factory=None, store_factory=None) -> str:
    """Args:
        args: the tool call arguments of the agent.
        vault_factory: builds the KeePass vault; the environment's by default.
        store_factory: builds the browser vault; the profile's by default.

    Returns:
        The JSON answer. It never carries a password or a TOTP seed.
    """
    try:
        sync = _sync_module()
        action, entry = _request(args)
        vault = _vault(vault_factory)
        store_factory = store_factory or sync.browser_vault
        if action == "sync":
            result = sync.mirror(vault, entry, store_factory)
        else:
            result = sync.register(vault, entry, _account(args, sync), store_factory)
        return json.dumps(result)
    except Exception as error:
        return json.dumps({"error": f"{type(error).__name__}: {error}"})


SCHEMA = {
    "description": (
        "Makes a KeePass login usable by the browser vault. sync: mirror an existing KeePass entry "
        "(needs a user name and URL) and get its handle. register: generate a password of the given length, "
        "store it in KeePass and mirror it, for a new account (needs user name, URL and length). Fill the form with browser_vault_fill; "
        "the password and TOTP seed never appear in an answer."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "entry": {"type": "string", "description": "KeePass entry path, e.g. Accounts/microblog"},
            "username": {"type": "string"},
            "url": {"type": "string"},
            "length": {"type": "integer", "minimum": 16, "maximum": 128},
        },
        "required": ["action", "entry"],
    },
}


def register(ctx: object) -> None:
    ctx.register_tool(
        name=TOOL_NAME,
        toolset=TOOLSET,
        schema=SCHEMA,
        handler=handle,
        description=SCHEMA["description"],
    )
