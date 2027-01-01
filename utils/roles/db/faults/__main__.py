from __future__ import annotations

import argparse
import itertools
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml
from utils.roles.db.faults.cluster import SHARED, Cluster, text_of
from utils.roles.db.faults.mariadb import MariadbCluster
from utils.roles.db.faults.openldap import LdapCluster
from utils.roles.db.faults.postgres import PostgresCluster
from utils.roles.db.faults.records import Sources
from utils.roles.db.faults.redis import RedisCluster
from utils.roles.db.faults.rounds import Round, now_ms
from utils.roles.db.faults.setting import FAULTS, HITS, LOSS, Setting
from utils.roles.mapping import ROLE_FILE_META_SERVICES

WRITER_SCRIPT = "scripts/tests/deploy/swarm/data/checker.sh"
BEHIND = "fall_behind.sh"


@dataclass(frozen=True)
class Engine:
    """
    Args:
        role: the role that runs it.
        cluster: how its cluster is asked and changed.
        sessions: the file with what every instance is asked for the records.
        programs: the folder of its role with this file, its held client and
            ``fall_behind.sh`` when a replica can be held back.
    """

    role: str
    cluster: type[Cluster]
    sessions: str
    programs: str = "tests/e2e/cli/kubernetes"

    @property
    def folder(self) -> Path:
        return PROJECT_ROOT / "roles" / self.role / self.programs

    @property
    def behind(self) -> Path:
        """The program that holds a replica back. Some engines have none."""
        return self.folder / BEHIND


ENGINES = {
    "mariadb": Engine("svc-db-mariadb", MariadbCluster, "sessions.sql"),
    "openldap": Engine("svc-db-openldap", LdapCluster, "ask.sh"),
    "postgres": Engine("svc-db-postgres", PostgresCluster, "sessions.sql"),
    "redis": Engine("svc-db-redis", RedisCluster, "sessions.txt", "files/shell/faults"),
}


def scripts_of(engine: Engine) -> dict[str, str]:
    """
    Args:
        engine: the engine whose clients run.

    Returns:
        The text of the programs of the clients and of the files they read.
    """
    own = engine.folder / "held_client"
    return {
        "writer.sh": read_text(str(PROJECT_ROOT / WRITER_SCRIPT)),
        "held.sh": text_of(SHARED, "held_client.sh"),
        **{path.name: read_text(str(path)) for path in sorted(own.iterdir())},
    }


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m utils.roles.db.faults")
    parser.add_argument("--engine", choices=sorted(ENGINES), default="postgres")
    parser.add_argument("--fault", required=True, action="append", choices=FAULTS)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--records", required=True, type=Path)
    parser.add_argument("--access", required=True, action="append")
    parser.add_argument("--fault-command", required=True)
    parser.add_argument("--application", required=True)
    parser.add_argument("--kubectl", default="kubectl")
    parser.add_argument("--watch-seconds", type=int, default=300)
    parser.add_argument("--pairs", type=int, default=1)
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--hits", choices=HITS, default=HITS[0])
    parser.add_argument("--behind", action="store_true")
    parser.add_argument("--change-command", default="")
    return parser.parse_args(argv)


def lost_too_much(
    record: dict[str, Any], on_purpose: list[int], allowed: float
) -> bool:
    """
    Args:
        record: the ``missing`` writes of one client, with the seconds from
            the first of them to the end of the old writer as
            ``missing_span_s``, None when a later one confirmed any of them.
        on_purpose: the write the test deleted.
        allowed: the seconds of confirmed writes the engine may lose when its
            writer dies, 0 for one that loses none.

    Returns:
        Whether other writes are missing than these.
    """
    if record["missing"] == on_purpose:
        return False
    if record["missing"] is None or on_purpose or not allowed:
        return True
    return record["missing_span_s"] is None or record["missing_span_s"] > allowed


def failed(record: dict[str, Any]) -> bool:
    """
    Args:
        record: what the clients of one round saw.

    Returns:
        Whether the round broke a promise. No confirmed write is lost, or for
        an engine that copies later only those of its last seconds. Where the
        instances are compared, the replicas hold the rows of the writer at the
        end. Before the lost server is back, writes are confirmed again, and no
        client waits on a connection that is gone. All of them work again within
        the target of the fault, if it has one.
    """
    on_purpose = (
        [record["deleted_on_purpose"]] if "deleted_on_purpose" in record else []
    )
    beside = record.get("cut_side")
    allowed = record.get("may_lose_s", 0)
    return (
        lost_too_much(record, on_purpose, allowed)
        or (
            beside is not None
            and (
                lost_too_much(beside, [], allowed)
                or beside["confirmed_after_the_move"] > 0
            )
        )
        or record.get("confirmed_with_two_gone") not in (None, 0)
        or not record["writes_again"]
        or record["stuck"] != []
        or record["differ"] not in (None, [])
        or is_late(record)
    )


def is_late(record: dict[str, Any]) -> bool:
    """
    Args:
        record: what the clients of one round saw.

    Returns:
        Whether a client waited longer than the target of the fault.
    """
    if record["target_s"] is None:
        return False
    return record["waited_s"] is None or record["waited_s"] > record["target_s"]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    engine = ENGINES[args.engine]
    folder = PROJECT_ROOT / "roles" / engine.role
    meta = load_yaml(folder / ROLE_FILE_META_SERVICES)[args.engine]
    unknown = set(args.fault) - {*meta["cluster"]["targets"], LOSS}
    if unknown:
        raise SystemExit(f"{engine.role} names no target for: {sorted(unknown)}")
    if args.behind and not engine.behind.is_file():
        raise SystemExit(f"{engine.role} has no way to hold a replica back")
    cluster = engine.cluster(
        args.kubectl,
        dict(entry.split("=", 1) for entry in args.access),
        engine.role,
        meta["cluster"]["name"],
        args.engine,
    )
    (port,) = meta["ports"]["local"].values()
    setting = Setting(
        application=args.application,
        image=cluster.image(meta),
        port=port,
        service=meta["modes"]["kubernetes"]["write_service"],
        scripts=scripts_of(engine),
        fault_command=args.fault_command,
        watch_seconds=args.watch_seconds,
        direct=args.direct,
        sources=Sources(
            folder=args.records,
            statement=read_text(str(engine.folder / engine.sessions)),
            script=text_of(SHARED, "connections.sh"),
            port=port,
            admin_port=meta["cluster"]["admin_port"],
        ),
        targets=meta["cluster"]["targets"],
        pairs=args.pairs,
        hits=args.hits,
        behind=read_text(str(engine.behind)) if args.behind else "",
        change=args.change_command,
        engine=args.engine,
        may_lose_s=meta["cluster"].get("loss_seconds", 0),
    )
    broken = False
    for fault, _number in itertools.product(args.fault, range(args.rounds)):
        record = Round(cluster, setting, fault, f"round-{now_ms()}").run()
        broken = broken or failed(record)
        line = json.dumps(record)
        print(line, flush=True)
        with args.results.open("a", encoding="utf-8") as results:
            results.write(f"{line}\n")
    return int(broken)


if __name__ == "__main__":
    sys.exit(main())
