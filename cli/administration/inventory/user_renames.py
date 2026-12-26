from __future__ import annotations

from typing import TYPE_CHECKING

from cli.administration.inventory.ruamel_io import dump_document, load_document

if TYPE_CHECKING:
    from pathlib import Path

RENAMED_USER_KEYS: dict[str, str] = {
    "web-app-grafana-breakglass": "grafana-breakglass",
    "web-app-mobilizon-atmo-bridge": "atmo-bridge",
    "web-app-openpost-breakglass": "openpost-breakglass",
    "web-app-pretix-breakglass": "pretix-breakglass",
    "web-app-semaphore-breakglass": "breakglass-admin",
    "web-app-wazuh-dashboard": "kibanaserver",
    "web-app-wazuh-api": "wazuh-wui",
}

MIGRATION_COMMAND = (
    "infinito administration inventory provision <inventory_dir> "
    "--inventory-file <scratch copy of the inventory file> --host <host> "
    "--vault-password-file <vault password file> "
    "--include '<comma-separated application ids>'"
)


def migrate_user_keys(host_vars_file: Path) -> list[str]:
    """
    Args:
        host_vars_file: the inventory file whose ``users`` mapping is migrated.

    Returns:
        The old keys that were moved; empty when the file needed nothing.

    Raises:
        SystemExit: the file holds both the old and the new key of a rename.
    """
    if not host_vars_file.exists():
        return []
    document = load_document(host_vars_file)
    users = document.get("users")
    if not hasattr(users, "items"):
        return []

    clashes = [
        f"users.{old} and users.{new}"
        for old, new in RENAMED_USER_KEYS.items()
        if old in users and new in users
    ]
    if clashes:
        raise SystemExit(
            f"{host_vars_file} holds both keys of a renamed user: "
            f"{'; '.join(clashes)}. Keep the entry you want under the new key "
            "and delete the old one."
        )

    moved = [old for old in RENAMED_USER_KEYS if old in users]
    for old in moved:
        position = list(users).index(old)
        users.insert(position, RENAMED_USER_KEYS[old], users.pop(old))
    if moved:
        dump_document(host_vars_file, document)
    return moved
