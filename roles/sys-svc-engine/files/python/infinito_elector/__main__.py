"""Entry point: ``python -m infinito_elector``; the options live in :mod:`.config`."""

from __future__ import annotations

import logging
import signal
import sys
import threading
from functools import partial
from typing import TYPE_CHECKING

from . import LEASE_SECONDS, RENEW_DEADLINE_SECONDS, RETRY_SECONDS
from .config import KUBERNETES, build_lock, build_role, build_transport, parse_args
from .elector import Elector, FatalError
from .kubernetes import REQUEST_SECONDS, KubernetesLeaseLock, WriterLabel
from .pulse import rest
from .roles import RESEED_EXIT_CODE, RESTART_EXIT_CODE, ReseedRequired, RestartRequired
from .sealed import SealedElector, SealedRole, end_engine
from .server import serve

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable, Sequence

    from .endpoint import Endpoint
    from .lock import Lock
    from .roles import Role


def build_donor(args: argparse.Namespace, role: Role) -> Callable[[bytes], int] | None:
    """The ``POST /seed`` handler of a MariaDB instance that has a seed port, else ``None``."""
    if args.engine != "mariadb" or not args.seed_port:
        return None
    from .mariadb_seed import Donor

    donor = Donor(
        host_id=args.host_id,
        role=role,
        secret_file=args.replication_password_file,
        seed_port=args.seed_port,
        seed_relay=args.seed_relay,
        user=args.mariadb_local_user,
        socket=args.mariadb_socket,
        pausing=not isinstance(role, SealedRole),
    )
    if isinstance(role, SealedRole):
        role.receiver = donor.receiver
    return donor.handle


def build_coordination(args: argparse.Namespace) -> tuple[Lock, Endpoint | None]:
    """The lock, and the routing to tell about the writer when it cannot ask."""
    if args.lock == KUBERNETES:
        transport = build_transport(args)
        return (
            KubernetesLeaseLock(
                transport, args.namespace, args.lease, args.host_id, ttl=LEASE_SECONDS
            ),
            WriterLabel(transport, args.namespace, args.pod_selector, args.pod),
        )
    return build_lock(args, args.key, args.host_id, LEASE_SECONDS), None


def renew_deadline(args: argparse.Namespace) -> float:
    """The age of the last renewal at which a failed one ends the writer."""
    if args.lock == KUBERNETES:
        return RENEW_DEADLINE_SECONDS - RETRY_SECONDS - REQUEST_SECONDS
    return RENEW_DEADLINE_SECONDS


def build_elector(args: argparse.Namespace) -> Elector:
    """The election with the guarantees the engine role can give.

    Raises:
        SystemExit: nobody named the process that the fence has to end.
    """
    lock, endpoint = build_coordination(args)
    role = build_role(args)
    build = Elector
    if isinstance(role, SealedRole):
        if args.engine_pid is None:
            raise SystemExit("the fence needs the process of the engine")
        build = partial(SealedElector, end=partial(end_engine, args.engine_pid))
    return build(
        lock,
        role,
        args.host_id,
        lease_seconds=LEASE_SECONDS,
        renew_deadline=renew_deadline(args),
        retry_seconds=RETRY_SECONDS,
        endpoint=endpoint,
    )


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    args = parse_args(argv)
    logging.getLogger("infinito_elector").info(
        "writer elector for %s starting", args.host_id
    )
    elector = build_elector(args)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    server = serve(
        elector.serving_writer,
        "0.0.0.0",  # noqa: S104 - health endpoint must be reachable from other containers
        args.port,
        build_donor(args, elector.role),
        elector.ready if isinstance(elector, SealedElector) else None,
    )
    try:
        elector.run(stop)
    except RestartRequired as error:
        logging.getLogger("infinito_elector").warning("%s", error)
        return RESTART_EXIT_CODE
    except ReseedRequired as error:
        logging.getLogger("infinito_elector").warning("%s", error)
        return RESEED_EXIT_CODE
    except FatalError as error:
        logging.getLogger("infinito_elector").error("%s", error)
        return 1
    finally:
        rest()
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
