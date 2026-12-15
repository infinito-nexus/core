from __future__ import annotations

TERMINAL_MODES = ("sandbox", "user", "root")
INCUS_GUEST_TYPES = ("lxc", "kvm")
SSH_BACKEND = "ssh"
VAULT_CREDENTIALS = ("vault_nextcloud_app_password", "vault_master_password")


def _terminal_refusals(terminal: dict, facts: dict) -> list[str]:
    mode = terminal.get("mode")
    if mode not in TERMINAL_MODES:
        return [
            f"services.hermes.terminal.mode '{mode}' is none of {', '.join(TERMINAL_MODES)}"
        ]
    if mode == "sandbox":
        return []
    if mode == "root":
        role = str(facts.get("virtualization_role") or "none")
        kind = str(facts.get("virtualization_type") or "none")
        if role != "guest" or kind not in INCUS_GUEST_TYPES:
            guests = ", ".join(INCUS_GUEST_TYPES)
            refusal = (
                f"services.hermes.terminal.mode 'root' needs an Incus container or VM (virtualization role "
                f"'guest', type one of {guests}), but the target reports role '{role}', type '{kind}'"
            )
            return [refusal]
    if not terminal.get("snapshot_api"):
        if not terminal["snapshot_required"]:
            return []
        refusal = (
            f"services.hermes.terminal.mode '{mode}' needs services.hermes.terminal.snapshot.api, the Incus "
            "API the instance snapshots itself through before every deploy and daily"
        )
        return [refusal]
    if not terminal.get("snapshot_server_certificate"):
        refusal = (
            "services.hermes.terminal.snapshot.api needs services.hermes.terminal.snapshot.server_certificate, "
            "the PEM file of the Incus server the snapshot client pins"
        )
        return [refusal]
    return []


def _vault_refusals(vault: dict) -> list[str]:
    if not vault.get("enabled"):
        return []
    url = str(vault.get("url") or "")
    if not url:
        refusals = [
            "services.hermes.vault.enabled needs services.hermes.vault.url, the base URL of the Nextcloud that holds the database"
        ]
    elif not url.lower().startswith("https://"):
        refusals = [
            "services.hermes.vault.url must start with https://, because the app password and the database travel over it"
        ]
    else:
        refusals = []
    credentials = vault.get("credentials") or {}
    return refusals + [
        f"services.hermes.vault.enabled needs secrets.credentials.{key} on this role in the inventory"
        for key in VAULT_CREDENTIALS
        if not credentials.get(key)
    ]


def _matrix_refusals(matrix: dict, vault: dict) -> list[str]:
    if not matrix.get("enabled"):
        return []
    refusals = [
        f"services.hermes.matrix.enabled needs services.hermes.matrix.{key}"
        for key in ("homeserver", "user", "entry")
        if not matrix.get(key)
    ]
    if not vault.get("enabled"):
        refusals.append(
            "services.hermes.matrix.enabled needs services.hermes.vault.enabled, because the Matrix access token comes from the vault"
        )
    return refusals


def hermes_refusals(
    terminal: dict, facts: dict, vault: dict, matrix: dict
) -> list[str]:
    """Args:
        terminal: ``mode``, ``snapshot_required``, ``snapshot_api`` and
            ``snapshot_server_certificate`` of services.hermes.terminal;
            ``snapshot_required`` false lets ``user`` and ``root`` run
            without a self-snapshot.
        facts: ansible_facts of the target host.
        vault: ``enabled`` and ``url`` of services.hermes.vault, and
            ``credentials``, the vault bootstrap secrets by their keys; only
            their presence is checked, no refusal names a value.
        matrix: ``enabled``, ``homeserver``, ``user`` and ``entry`` of
            services.hermes.matrix.

    Returns:
        Every reason the deploy refuses these settings; empty when it may
        proceed.
    """
    return (
        _terminal_refusals(terminal, facts or {})
        + _vault_refusals(vault)
        + _matrix_refusals(matrix, vault)
    )


def hermes_terminal_config(mode: str, ssh: dict) -> dict:
    """Args:
        mode: services.hermes.terminal.mode.
        ssh: ``host``, ``port``, ``user``, ``key`` and ``cwd`` of the SSH
            backend.

    Returns:
        The ``terminal`` section of the agent's config.yaml; empty in sandbox
        mode, so the agent keeps its local backend inside the container.
    """
    if mode == "sandbox":
        return {}
    return {
        "backend": SSH_BACKEND,
        "ssh_host": ssh["host"],
        "ssh_port": int(ssh["port"]),
        "ssh_user": ssh["user"],
        "ssh_key": ssh["key"],
        "cwd": ssh["cwd"],
    }


class FilterModule:
    def filters(self) -> dict:
        return {
            "hermes_refusals": hermes_refusals,
            "hermes_terminal_config": hermes_terminal_config,
        }
