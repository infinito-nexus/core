from __future__ import annotations

TERMINAL_MODES = ("sandbox", "user", "root")
INCUS_GUEST_TYPES = ("lxc", "kvm")
SSH_BACKEND = "ssh"
BOT_DESKTOP_LOCATIONS = ("auto", "terminal", "gateway")
VAULT_CREDENTIALS = {
    "vault_nextcloud_app_password": "vault_nextcloud_app_password or secrets.credentials.account_password",
    "vault_master_password": "vault_master_password",
}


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
        f"services.hermes.vault.enabled needs secrets.credentials.{VAULT_CREDENTIALS[key]} on this role in the inventory"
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
    if not (matrix.get("token") or matrix.get("password") or vault.get("enabled")):
        refusals.append(
            "services.hermes.matrix.enabled needs secrets.credentials.matrix_access_token or "
            "secrets.credentials.account_password on this role in the inventory, "
            "or services.hermes.vault.enabled, which supplies the Matrix access token from its entry"
        )
    return refusals


def _telegram_refusals(telegram: dict) -> list[str]:
    if not telegram.get("enabled"):
        return []
    refusals = []
    if not telegram.get("token"):
        refusals.append(
            "services.hermes.telegram.enabled needs secrets.credentials.telegram_bot_token on this role in the inventory"
        )
    if not telegram.get("allowed_users"):
        refusals.append(
            "services.hermes.telegram.enabled needs services.hermes.telegram.allowed_users, the numeric Telegram user IDs "
            "the bot answers, so no stranger reaches the agent"
        )
    return refusals


def hermes_charter_refusals(charter: dict) -> list[str]:
    """Args:
        charter: ``enabled``, ``repository``, ``branch`` and ``path`` of
            services.hermes.charter.

    Returns:
        One refusal per key an enabled charter lacks; empty otherwise.
    """
    if not charter.get("enabled"):
        return []
    return [
        f"services.hermes.charter.enabled needs services.hermes.charter.{key}"
        for key in ("repository", "branch", "path")
        if not charter.get(key)
    ]


def hermes_bot_desktop_refusals(location: str) -> list[str]:
    """Args:
        location: services.hermes.bot_desktop.location.

    Returns:
        One refusal naming the accepted values when the location is none of
        them; empty otherwise.
    """
    if location in BOT_DESKTOP_LOCATIONS:
        return []
    allowed = ", ".join(BOT_DESKTOP_LOCATIONS)
    return [
        f"services.hermes.bot_desktop.location {location!r} must be one of {allowed}"
    ]


def hermes_refusals(
    terminal: dict, facts: dict, vault: dict, matrix: dict, telegram: dict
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
            services.hermes.matrix, ``token``, the inventory access token,
            and ``password``, the account password; without both the token
            comes from the vault.
        telegram: ``enabled`` and ``allowed_users`` of
            services.hermes.telegram, and ``token``, the bot token.

    Returns:
        Every reason the deploy refuses these settings; empty when it may
        proceed.
    """
    return (
        _terminal_refusals(terminal, facts or {})
        + _vault_refusals(vault)
        + _matrix_refusals(matrix, vault)
        + _telegram_refusals(telegram)
    )


def hermes_chat_env(matrix: dict, telegram: dict) -> dict:
    """Args:
        matrix: ``enabled``, ``homeserver``, ``user`` and ``allowed_users``
            of services.hermes.matrix, ``token``, the inventory access token,
            and ``password``, the account password the gateway signs in with
            while the token is empty; both empty leave the token to the vault
            export.
        telegram: ``enabled`` and ``allowed_users`` of
            services.hermes.telegram, and ``token``, the bot token.

    Returns:
        The environment variables the agent's Matrix and Telegram gateways
        read, by name; empty for a gateway that is off.
    """
    env = {}
    if matrix.get("enabled"):
        env["MATRIX_HOMESERVER"] = matrix["homeserver"]
        env["MATRIX_USER_ID"] = matrix["user"]
        env["MATRIX_ALLOWED_USERS"] = ",".join(
            str(user) for user in matrix["allowed_users"]
        )
        if matrix.get("token"):
            env["MATRIX_ACCESS_TOKEN"] = matrix["token"]
        elif matrix.get("password"):
            env["MATRIX_PASSWORD"] = matrix["password"]
    if telegram.get("enabled"):
        env["TELEGRAM_BOT_TOKEN"] = telegram["token"]
        env["TELEGRAM_ALLOWED_USERS"] = ",".join(
            str(user) for user in telegram["allowed_users"]
        )
    return env


def hermes_terminal_config(mode: str, ssh: dict) -> dict:
    """Args:
        mode: services.hermes.terminal.mode.
        ssh: ``host``, ``port``, ``user``, ``key`` and ``cwd`` of the SSH
            backend, and ``env``, the names of the agent's environment
            variables the terminal receives over ``SendEnv``.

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
        "env_passthrough": list(ssh["env"]),
    }


class FilterModule:
    def filters(self) -> dict:
        return {
            "hermes_bot_desktop_refusals": hermes_bot_desktop_refusals,
            "hermes_chat_env": hermes_chat_env,
            "hermes_charter_refusals": hermes_charter_refusals,
            "hermes_refusals": hermes_refusals,
            "hermes_terminal_config": hermes_terminal_config,
        }
