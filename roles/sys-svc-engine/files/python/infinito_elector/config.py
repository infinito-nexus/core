"""Command line and environment of the elector, and the engine role it drives.

Every option also reads an ``ELECTOR_*`` environment variable, so a compose
or stack file can configure the process without a command line. Deployment
settings carry no built-in value: the caller passes every one of them, and the
options of the selected engine, or the process refuses to start. Only the lock
has one, ``etcd``.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import TYPE_CHECKING

from .lock import EtcdLeaseLock, http_transport

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Any

    from .roles import Role

ETCD = "etcd"
LOCK_OPTIONS = {
    ETCD: ("etcd_endpoints", "etcd_user", "etcd_password_file", "key"),
    "kubernetes": (
        "api_server",
        "api_token_file",
        "api_ca_file",
        "namespace",
        "lease",
        "pod",
        "pod_selector",
    ),
}
ENGINE_OPTIONS = {
    "mariadb": (
        "mariadb_defaults_file",
        "mariadb_socket",
        "mariadb_local_user",
        "replication_user",
        "replication_password_file",
    ),
    "openldap": (
        "ldap_database_dn",
        "ldap_suffix",
        "ldap_bind_dn",
        "ldap_bind_password_file",
    ),
}


def _from_env(name: str, required: bool = True) -> dict[str, Any]:
    """Return the argparse kwargs of an option fed by ``ELECTOR_<name>``.

    Args:
        name: environment suffix of the option.
        required: whether the option must be set when the variable is absent.
    """
    value = os.environ.get(f"ELECTOR_{name}")
    return {"default": value or None, "required": required and not value}


def read_secret(path: str) -> str:
    return Path(path).read_text(encoding="utf-8").strip()


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="infinito_elector")
    add = parser.add_argument
    add("--engine", choices=tuple(ENGINE_OPTIONS), **_from_env("ENGINE"))
    add("--host-id", **_from_env("HOST_ID"))
    add(
        "--peers",
        help="comma-separated host ids of every instance",
        **_from_env("PEERS"),
    )
    add("--peer-template", **_from_env("PEER_TEMPLATE"))
    add(
        "--lock",
        choices=tuple(LOCK_OPTIONS),
        default=os.environ.get("ELECTOR_LOCK") or ETCD,
    )
    add("--etcd-endpoints", **_from_env("ETCD_ENDPOINTS", False))
    add("--etcd-user", **_from_env("ETCD_USER", False))
    add("--etcd-password-file", **_from_env("ETCD_PASSWORD_FILE", False))
    add("--etcd-ca-file", **_from_env("ETCD_CA_FILE", False))
    add("--key", **_from_env("KEY", False))
    add("--api-server", **_from_env("API_SERVER", False))
    add("--api-token-file", **_from_env("API_TOKEN_FILE", False))
    add("--api-ca-file", **_from_env("API_CA_FILE", False))
    add("--namespace", **_from_env("NAMESPACE", False))
    add("--lease", **_from_env("LEASE", False))
    add("--pod", **_from_env("POD", False))
    add("--pod-selector", **_from_env("POD_SELECTOR", False))
    add("--port", type=int, **_from_env("PORT"))
    add("--mariadb-defaults-file", **_from_env("MARIADB_DEFAULTS_FILE", False))
    add("--mariadb-socket", **_from_env("MARIADB_SOCKET", False))
    add("--mariadb-local-user", **_from_env("MARIADB_LOCAL_USER", False))
    add("--seed-port", type=int, **_from_env("SEED_PORT", False))
    add("--seed-relay", **_from_env("SEED_RELAY", False))
    add("--replication-user", **_from_env("REPLICATION_USER", False))
    add(
        "--replication-password-file",
        **_from_env("REPLICATION_PASSWORD_FILE", False),
    )
    add("--ldap-database-dn", **_from_env("LDAP_DATABASE_DN", False))
    add("--ldap-suffix", **_from_env("LDAP_SUFFIX", False))
    add("--ldap-bind-dn", **_from_env("LDAP_BIND_DN", False))
    add("--ldap-bind-password-file", **_from_env("LDAP_BIND_PASSWORD_FILE", False))
    args = parser.parse_args(argv)
    for kind, name, known in (
        ("engine", args.engine, ENGINE_OPTIONS),
        ("lock", args.lock, LOCK_OPTIONS),
    ):
        if name not in known:
            parser.error(f"unknown {kind} {name!r}; known: {', '.join(known)}")
        missing = [
            "--" + option.replace("_", "-")
            for option in known[name]
            if not getattr(args, option)
        ]
        if missing:
            parser.error(f"{kind} {name} requires: {', '.join(missing)}")
    if args.seed_port and not args.seed_relay:
        parser.error("--seed-port requires --seed-relay")
    return args


def build_lock(
    args: argparse.Namespace, key: str, identity: str, ttl: int
) -> EtcdLeaseLock:
    """One etcd key, reached with the elector's own endpoints and login.

    Args:
        args: the parsed options.
        key: the key, below the prefix the etcd user may write.
        identity: host id stored as the key's value.
        ttl: lease TTL in seconds.
    """
    return EtcdLeaseLock(
        http_transport(
            [url.strip() for url in args.etcd_endpoints.split(",") if url.strip()],
            ca_file=args.etcd_ca_file or None,
        ),
        key,
        identity,
        ttl=ttl,
        user=args.etcd_user,
        password=read_secret(args.etcd_password_file),
    )


def build_role(args: argparse.Namespace) -> Role:
    peers = [peer.strip() for peer in args.peers.split(",") if peer.strip()]

    def address(host: str) -> str:
        return args.peer_template.format(engine=args.engine, host=host)

    if args.engine == "mariadb":
        from .mariadb import MariaDBRole

        return MariaDBRole(
            host_id=args.host_id,
            peers=peers,
            defaults_file=args.mariadb_defaults_file,
            socket=args.mariadb_socket,
            local_user=args.mariadb_local_user,
            peer_address=address,
            replication_user=args.replication_user,
            replication_password=lambda: read_secret(args.replication_password_file),
        )
    from .openldap import OpenLDAPRole

    return OpenLDAPRole(
        host_id=args.host_id,
        peers=peers,
        database_dn=args.ldap_database_dn,
        suffix=args.ldap_suffix,
        peer_url=lambda host: f"ldap://{address(host)}",
        bind_dn=args.ldap_bind_dn,
        bind_password_file=args.ldap_bind_password_file,
    )
