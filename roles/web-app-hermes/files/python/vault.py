from __future__ import annotations

import argparse
import importlib.util
import json
import os
import secrets
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

STORE_FILE = "credential_store.py"
TOOL_NAME = "credential_vault"
TOOLSET = "infinito_vault"
ACTIONS = ("list", "show", "add", "edit", "delete", "import_env", "share_upload")
SHAREABLE_ENV = "HERMES_VAULT_SHAREABLE_PATHS"
LINK_SUFFIX = "-link"


def _load_store() -> object:
    spec = importlib.util.spec_from_file_location(
        "infinito_credential_store", Path(__file__).with_name(STORE_FILE)
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


store = _load_store()


def handle(
    args: dict,
    vault_factory: Callable[[], object] | None = None,
    env: dict | None = None,
) -> str:
    """Args:
        args: the tool call arguments of the agent.
        vault_factory: builds the vault; the environment's by default.
        env: the environment ``import_env`` reads; the process's by default.

    Returns:
        The JSON answer of the tool, an ``error`` key on failure.
    """
    environment = dict(os.environ) if env is None else env
    try:
        factory = vault_factory or (lambda: store.Vault(store.Settings(environment)))
        return json.dumps(_dispatch(factory(), args, environment))
    except (store.VaultError, ValueError) as error:
        return json.dumps({"error": str(error)})


def _dispatch(vault: object, args: dict, env: dict) -> dict:
    action = args.get("action")
    entry = str(args.get("entry") or "")
    if action not in ACTIONS:
        raise store.VaultError(f"action must be one of {', '.join(ACTIONS)}")
    if action == "list":
        return {"entries": vault.list(str(args.get("group") or ""))}
    if not entry:
        raise store.VaultError(f"{action} needs an entry")
    if action == "show":
        return {"entry": entry, "fields": vault.show(entry)}
    if action == "delete":
        return {"entry": entry, "result": vault.delete(entry, True)}
    if action in SPECIAL:
        return SPECIAL[action](vault, entry, args, env)
    return _store(vault, action, entry, args)


def _import_env(vault: object, entry: str, args: dict, env: dict) -> dict:
    variable = str(args.get("variable") or "")
    vault.import_env(entry, variable, env)
    return {"entry": entry, "variable": variable, "result": "stored"}


def _shareable_folder(path: str, env: dict) -> str:
    folder = path.strip("/")
    if SHAREABLE_ENV not in env:
        raise store.VaultError(
            f"{SHAREABLE_ENV} is unset; the deploy renders it from services.hermes.vault.shareable_paths"
        )
    try:
        shareable = json.loads(env[SHAREABLE_ENV])
    except ValueError:
        shareable = None
    if not isinstance(shareable, list) or not all(
        isinstance(p, str) for p in shareable
    ):
        raise store.VaultError(f"{SHAREABLE_ENV} is no JSON list of paths")
    if not folder or folder not in [p.strip("/") for p in shareable]:
        raise store.VaultError(f"{path} is not a shareable path")
    return folder


def _share_upload(vault: object, entry: str, args: dict, env: dict) -> dict:
    folder = _shareable_folder(str(args.get("path") or ""), env)
    password = secrets.token_urlsafe(store.PASSWORD_LENGTH)
    share, link = vault.dav.share_upload(vault.settings.url, f"/{folder}", password)
    try:
        vault.set_secrets("share-upload", {entry: password, entry + LINK_SUFFIX: link})
    except Exception:
        vault.dav.unshare(vault.settings.url, share)
        raise
    return {
        "entry": entry,
        "link_entry": entry + LINK_SUFFIX,
        "path": f"/{folder}",
        "share_id": share,
        "permissions": "upload only",
        "result": "stored",
    }


SPECIAL = {"import_env": _import_env, "share_upload": _share_upload}


def _store(vault: object, action: str, entry: str, args: dict) -> dict:
    options = {key: str(args.get(key) or "") for key in ("username", "url", "notes")}
    length = _length(args.get("length"))
    if action == "add":
        vault.add(entry, length=length, **options)
    else:
        vault.edit(entry, generate=bool(args.get("generate")), length=length, **options)
    return {"entry": entry, "result": "stored"}


def _length(value: object) -> int:
    if value is None:
        return store.PASSWORD_LENGTH
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not store.PASSWORD_LENGTH_MIN <= value <= store.PASSWORD_LENGTH_MAX
    ):
        raise store.VaultError(
            f"length must be an integer from {store.PASSWORD_LENGTH_MIN} to {store.PASSWORD_LENGTH_MAX}"
        )
    return value


SCHEMA = {
    "description": (
        "Your own credential vault, a KeePassXC database in your Nextcloud. list and show entries, "
        "add an entry with a generated password, edit one, or delete one. import_env stores the "
        "value of an allowlisted environment variable (variable) as an entry's password. "
        "share_upload creates a password-protected, upload-only public link to an allowlisted "
        "Nextcloud folder (path) and stores its password in entry and the link in entry-link. "
        "Passwords and links never appear in an answer; services get them at start-up. A "
        "delete waits until the operator approves it."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "entry": {"type": "string", "description": "Entry path, e.g. Mail/walle"},
            "group": {"type": "string"},
            "variable": {
                "type": "string",
                "description": "Environment variable name for import_env, e.g. GITHUB_TOKEN",
            },
            "path": {
                "type": "string",
                "description": "Nextcloud folder for share_upload, e.g. /Uploads",
            },
            "username": {"type": "string"},
            "url": {"type": "string"},
            "notes": {"type": "string"},
            "length": {
                "type": "integer",
                "minimum": store.PASSWORD_LENGTH_MIN,
                "maximum": store.PASSWORD_LENGTH_MAX,
            },
            "generate": {"type": "boolean"},
        },
        "required": ["action"],
    },
}


def approval_gate(tool_name: str, args: dict, **_: object) -> dict | None:
    """Args:
        tool_name: the tool the agent is about to call.
        args: its arguments.

    Returns:
        The Hermes approve directive for a vault delete, else None.
    """
    if tool_name != TOOL_NAME or (args or {}).get("action") != "delete":
        return None
    entry = str(args.get("entry") or "")
    return {
        "action": "approve",
        "message": f"Delete vault entry {entry}",
        "rule_key": f"{TOOL_NAME}:delete:{entry}",
    }


def register(ctx: object) -> None:
    """Args:
    ctx: the Hermes plugin context.
    """
    ctx.register_hook("pre_tool_call", approval_gate)
    ctx.register_tool(
        name=TOOL_NAME,
        toolset=TOOLSET,
        schema=SCHEMA,
        handler=handle,
        description=SCHEMA["description"],
    )


def main(
    argv: list | None = None,
    env: dict | None = None,
    runner: Callable[[list, str], tuple[int, str, str]] = store.subprocess_runner,
) -> int:
    """Args:
        argv: the command line without the program name.
        env: the environment; the process's by default.
        runner: runs keepassxc-cli.

    Returns:
        The exit code.
    """
    parser = argparse.ArgumentParser(prog="vault")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("env")
    attach = commands.add_parser("import-file")
    attach.add_argument("entry")
    attach.add_argument("name")
    attach.add_argument("source")
    options = parser.parse_args(argv)
    try:
        vault = store.Vault(
            store.Settings(dict(os.environ) if env is None else env), runner
        )
        if options.command == "init":
            print(vault.init())
        elif options.command == "env":
            lines = vault.exports()
            if lines:
                print("\n".join(lines))
        else:
            print(vault.import_file(options.entry, options.name, options.source))
    except store.VaultError as error:
        print(f"vault: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
