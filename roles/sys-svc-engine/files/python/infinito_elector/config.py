"""Command line and environment of the elector, and the engine role it drives.

Every option also reads an ``ELECTOR_*`` environment variable, so a compose
or stack file can configure the process without a command line. Deployment
settings carry no built-in value: the caller passes every one of them, and the
options of the selected engine, or the process refuses to start. Only the lock
has one, ``etcd``.
"""

from __future__ import annotations

import argparse
import ipaddress
import os
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from .kubernetes import REQUEST_SECONDS, LeaseNote, api_transport
from .lock import EMPTY_NOTE_SECONDS, EtcdLeaseLock, http_transport

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from typing import Any

    from .kubernetes import Transport
    from .lock import Note
    from .roles import Role

ETCD = "etcd"
KUBERNETES = "kubernetes"
LOCK_OPTIONS = {
    ETCD: ("etcd_endpoints", "etcd_user", "etcd_password_file", "key"),
    KUBERNETES: (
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


def is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def peers_of(args: argparse.Namespace) -> list[str]:
    """
    Args:
        args: the parsed options.

    Returns:
        The host id of every instance.
    """
    return [peer.strip() for peer in args.peers.split(",") if peer.strip()]


def address_of(args: argparse.Namespace) -> Callable[[str], str]:
    """
    Args:
        args: the parsed options.

    Returns:
        Where an instance listens, by its host id.
    """
    if args.peer_addresses:
        given = args.peer_addresses.split()
        return dict(zip(peers_of(args), given, strict=True)).__getitem__
    return lambda host: args.peer_template.format(engine=args.engine, host=host)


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
    add(
        "--peer-template",
        help="address of an instance with {host} in place of its host id",
        **_from_env("PEER_TEMPLATE", False),
    )
    add(
        "--peer-addresses",
        help="IP addresses in the order of --peers, for hosts without a name service",
        **_from_env("PEER_ADDRESSES", False),
    )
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
    add(
        "--engine-pid",
        type=int,
        help="process of the engine, which the fence ends",
        **_from_env("ENGINE_PID", False),
    )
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
    if not args.peer_addresses and not args.peer_template:
        parser.error("--peer-template or --peer-addresses is required")
    if args.peer_addresses:
        given = args.peer_addresses.split()
        if len(given) != len(peers_of(args)) or not all(map(is_address, given)):
            parser.error("--peer-addresses needs an IP address for each of --peers")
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


def build_transport(args: argparse.Namespace) -> Transport:
    """The way to the API server, with the account of the pod.

    Args:
        args: the parsed options.
    """
    return api_transport(
        args.api_server,
        args.api_token_file,
        args.api_ca_file,
        timeout=REQUEST_SECONDS,
    )


def build_note(args: argparse.Namespace, host: str) -> Note:
    """The word "I am empty" of one instance, beside the lock of the writer.

    Args:
        args: the parsed options.
        host: host id of the instance that gives the word.
    """
    if args.lock == KUBERNETES:
        return LeaseNote(
            build_transport(args),
            args.namespace,
            f"{args.lease}-empty-{host}",
            host,
            ttl=EMPTY_NOTE_SECONDS,
        )
    prefix = args.key.rsplit("/", 1)[0]
    return build_lock(args, f"{prefix}/empty/{host}", host, EMPTY_NOTE_SECONDS)


def build_role(args: argparse.Namespace) -> Role:
    peers, address = peers_of(args), address_of(args)
    if args.engine == "mariadb":
        from .mariadb import MariaDBRole
        from .mariadb_sealed import SealedMariaDBRole

        build = MariaDBRole
        if args.lock == KUBERNETES:
            build = partial(SealedMariaDBRole, note=partial(build_note, args))
        return build(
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
