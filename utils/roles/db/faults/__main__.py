from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml
from utils.roles.db.faults.cluster import Cluster
from utils.roles.db.faults.records import Sources
from utils.roles.db.faults.rounds import Round, now_ms
from utils.roles.db.faults.setting import FAULTS, HITS, Setting
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = "svc-db-postgres"
ENGINE = "postgres"
SCRIPTS = {
    "writer.sh": "scripts/tests/deploy/swarm/data/checker.sh",
    "held.sh": f"roles/{ROLE}/tests/e2e/cli/kubernetes/held_client.sh",
    **{
        f"{name}.sql": f"roles/{ROLE}/tests/e2e/cli/kubernetes/held_client/{name}.sql"
        for name in ("open", "wait", "answered", "nothing", "write")
    },
}
BEHIND = f"roles/{ROLE}/tests/e2e/cli/kubernetes/fall_behind.sh"
SESSIONS = f"roles/{ROLE}/tests/e2e/cli/kubernetes/sessions.sql"
CONNECTIONS = f"roles/{ROLE}/tests/e2e/cli/kubernetes/connections.sh"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m utils.roles.db.faults")
    parser.add_argument("--fault", required=True, choices=FAULTS)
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


def failed(record: dict[str, Any]) -> bool:
    """
    Args:
        record: what the clients of one round saw.

    Returns:
        Whether the round broke a promise. No confirmed write is lost. Before
        the lost server is back, writes are confirmed again, and no client
        waits on a connection that is gone. All of them work again within the
        target of the fault, if it has one.
    """
    on_purpose = (
        [record["deleted_on_purpose"]] if "deleted_on_purpose" in record else []
    )
    beside = record.get("cut_side")
    return (
        record["missing"] != on_purpose
        or (
            beside is not None
            and (beside["missing"] != [] or beside["confirmed_after_the_move"] > 0)
        )
        or record.get("confirmed_with_two_gone") not in (None, 0)
        or not record["writes_again"]
        or record["stuck"] != []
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
    meta = load_yaml(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES)[ENGINE]
    cluster = Cluster(
        args.kubectl,
        dict(entry.split("=", 1) for entry in args.access),
        ROLE,
        meta["cluster"]["name"],
        ENGINE,
    )
    port = meta["ports"]["local"][ENGINE]
    setting = Setting(
        application=args.application,
        image=f"{meta['cluster']['image']}:{meta['cluster']['tag']}",
        port=port,
        service=meta["modes"]["kubernetes"]["write_service"],
        scripts={
            name: read_text(str(PROJECT_ROOT / path)) for name, path in SCRIPTS.items()
        },
        fault_command=args.fault_command,
        watch_seconds=args.watch_seconds,
        direct=args.direct,
        sources=Sources(
            folder=args.records,
            statement=read_text(str(PROJECT_ROOT / SESSIONS)),
            script=read_text(str(PROJECT_ROOT / CONNECTIONS)),
            port=port,
            admin_port=meta["cluster"]["admin_port"],
        ),
        targets=meta["cluster"]["targets"],
        pairs=args.pairs,
        hits=args.hits,
        behind=read_text(str(PROJECT_ROOT / BEHIND)) if args.behind else "",
        change=args.change_command,
    )
    broken = False
    for _number in range(args.rounds):
        record = Round(cluster, setting, args.fault, f"round-{now_ms()}").run()
        broken = broken or failed(record)
        line = json.dumps(record)
        print(line, flush=True)
        with args.results.open("a", encoding="utf-8") as results:
            results.write(f"{line}\n")
    return int(broken)


if __name__ == "__main__":
    sys.exit(main())
