from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SNAPSHOT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}")
CHAIN = "DOCKER-USER"


def _run(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(list(args), capture_output=True, text=True, check=check)


def _incus(*args: str) -> str:
    return _run("incus", *args).stdout


def egress_rules(bridge: str, uplink: str) -> list[list[str]]:
    """Args:
        bridge: the instance bridge.
        uplink: the host's uplink interface.

    Returns:
        The DOCKER-USER rules that let the bridge out through the uplink and
        let only the replies back in.
    """
    return [
        ["-i", bridge, "-o", uplink, "-j", "ACCEPT"],
        [
            "-i",
            uplink,
            "-o",
            bridge,
            "-m",
            "conntrack",
            "--ctstate",
            "RELATED,ESTABLISHED",
            "-j",
            "ACCEPT",
        ],
    ]


def _allow_egress(bridge: str, uplink: str) -> None:
    if _run("iptables", "-n", "-L", CHAIN, check=False).returncode != 0:
        return
    for rule in egress_rules(bridge, uplink):
        if _run("iptables", "-C", CHAIN, *rule, check=False).returncode != 0:
            _run("iptables", "-I", CHAIN, *rule)


def _retire_egress(bridge: str, uplink: str) -> None:
    if _run("iptables", "-n", "-L", CHAIN, check=False).returncode != 0:
        return
    for rule in egress_rules(bridge, uplink):
        while _run("iptables", "-C", CHAIN, *rule, check=False).returncode == 0:
            _run("iptables", "-D", CHAIN, *rule)


def owned_instances(
    certificates: list, marker: str, certificate_prefix: str, project_prefix: str
) -> dict[str, str]:
    """Args:
        certificates: ``incus query /1.0/certificates?recursion=1``.
        marker: the description the role writes on each snapshot trust entry.
        certificate_prefix: the prefix of a snapshot certificate's name.
        project_prefix: the prefix of an instance's project.

    Returns:
        ``{instance: project}`` for every trust entry the role created that is
        restricted to exactly its instance's project.
    """
    owned = {}
    for certificate in certificates:
        name = certificate["name"]
        if certificate["description"] != marker or not name.startswith(
            certificate_prefix
        ):
            continue
        instance = name[len(certificate_prefix) :]
        project = f"{project_prefix}{instance}"
        if certificate["restricted"] is True and certificate["projects"] == [project]:
            owned[instance] = project
    return owned


def restore_plan(snapshots: list, request_prefix: str) -> tuple[list[str], str | None]:
    """Args:
        snapshots: ``incus query /1.0/instances/<name>/snapshots?recursion=1``.
        request_prefix: the prefix that turns a snapshot into a restore request.

    Returns:
        The request snapshots to delete, and the target of the newest request
        whose target is a real snapshot of the same instance and no request
        itself, None when no request names one.
    """
    names = {snapshot["name"] for snapshot in snapshots}
    requests = sorted(
        (
            snapshot
            for snapshot in snapshots
            if snapshot["name"].startswith(request_prefix)
        ),
        key=lambda snapshot: snapshot["created_at"],
    )
    target = None
    for request in requests:
        wanted = request["name"][len(request_prefix) :]
        if (
            SNAPSHOT_NAME.fullmatch(wanted)
            and wanted in names
            and not wanted.startswith(request_prefix)
        ):
            target = wanted
    return [request["name"] for request in requests], target


def prune_plan(
    snapshots: list, request_prefix: str, keep: int, protect: int
) -> list[str]:
    """Args:
        snapshots: ``incus query /1.0/instances/<name>/snapshots?recursion=1``.
        request_prefix: the prefix that turns a snapshot into a restore request.
        keep: how many of the newest snapshots of the instance stay.
        protect: how many of the oldest snapshots of the instance stay.

    Returns:
        Every snapshot between the oldest ``protect`` and the newest ``keep``,
        oldest first; restore requests are not counted, the restore pass
        deletes them.
    """
    kept = sorted(
        (s for s in snapshots if not s["name"].startswith(request_prefix)),
        key=lambda snapshot: snapshot["created_at"],
    )[protect:]
    return [snapshot["name"] for snapshot in kept[: max(len(kept) - keep, 0)]]


def disk_only(server: dict, extension: str) -> bool:
    """Args:
        server: ``incus query /1.0``.
        extension: the API extension of disk-only restore.

    Returns:
        Whether the server restores a snapshot's disk without its config.
    """
    return extension in server["api_extensions"]


def _serve(
    instance: str, project: str, request_prefix: str, keep: int, protect: int
) -> None:
    path = f"/1.0/instances/{instance}"
    snapshots = json.loads(
        _incus("query", f"{path}/snapshots?recursion=1&project={project}")
    )
    requests, target = restore_plan(snapshots, request_prefix)
    for request in requests:
        _incus("snapshot", "delete", instance, request, "--project", project)
    if target is not None:
        _incus(
            "snapshot", "restore", instance, target, "--diskonly", "--project", project
        )
        print(f"{project}/{instance} restored to {target}")
    elif requests:
        print(f"{project}/{instance}: dropped {', '.join(requests)}, no target")
    pruned = prune_plan(snapshots, request_prefix, keep, protect)
    for snapshot in pruned:
        _incus("snapshot", "delete", instance, snapshot, "--project", project)
    if pruned:
        print(
            f"{project}/{instance}: kept the oldest {protect} and the newest {keep},"
            f" pruned {', '.join(pruned)}"
        )


def _counts(items: list[str]) -> dict[str, int]:
    return {name: int(count) for name, count in (item.split("=", 1) for item in items)}


def _serve_owned(args: argparse.Namespace) -> list[str]:
    owned = owned_instances(
        json.loads(_incus("query", "/1.0/certificates?recursion=1")),
        args.marker,
        args.certificate_prefix,
        args.project_prefix,
    )
    keep = _counts(args.keep)
    protect = _counts(args.protect)
    failed = []
    for instance, project in sorted(owned.items()):
        if instance not in keep or instance not in protect:
            print(
                f"ALERT {project}/{instance}: no snapshot count to keep or protect",
                file=sys.stderr,
            )
            failed.append(instance)
            continue
        try:
            _serve(
                instance,
                project,
                args.request_prefix,
                keep[instance],
                protect[instance],
            )
        except subprocess.CalledProcessError as error:
            print(f"{project}/{instance}: {error.stderr.strip()}", file=sys.stderr)
            failed.append(instance)
    return failed


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bridge", required=True)
    parser.add_argument("--uplink", required=True)
    parser.add_argument("--marker")
    parser.add_argument("--certificate-prefix")
    parser.add_argument("--project-prefix")
    parser.add_argument("--request-prefix")
    parser.add_argument("--disk-only-extension")
    parser.add_argument("--pause-file")
    parser.add_argument("--keep", nargs="+", metavar="INSTANCE=COUNT")
    parser.add_argument("--protect", nargs="+", metavar="INSTANCE=COUNT")
    parser.add_argument("--retire", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = _arguments()
    if args.retire:
        _retire_egress(args.bridge, args.uplink)
        return 0
    failed = []
    try:
        _allow_egress(args.bridge, args.uplink)
    except subprocess.CalledProcessError as error:
        print(f"egress of {args.bridge}: {error.stderr.strip()}", file=sys.stderr)
        failed.append(args.bridge)
    if args.marker is None:
        return 1 if failed else 0
    if Path(args.pause_file).exists():
        print(f"a deploy holds {args.pause_file}, no restore request is served")
        return 1 if failed else 0
    if not disk_only(json.loads(_incus("query", "/1.0")), args.disk_only_extension):
        print(
            "ALERT no restore request is served: Incus lacks "
            f"{args.disk_only_extension}",
            file=sys.stderr,
        )
        return 1
    failed += _serve_owned(args)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
