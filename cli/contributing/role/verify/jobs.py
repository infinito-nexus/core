from __future__ import annotations

import json
from typing import TYPE_CHECKING

from cli.contributing.role.repository.render import PIN_FILE
from cli.contributing.role.verify.hashes import sha256
from cli.meta.ci import matrix, query
from utils.github.variant import axes, network, pools, vpn

if TYPE_CHECKING:
    from pathlib import Path


def job_list(role: str) -> list[dict[str, str]]:
    """
    Args:
        role: a role under the ``roles/`` of this core checkout.

    Returns:
        Every deploy job core's axis logic gives *role* over the whole
        pools: each variant in every mode, network and mesh combination it
        can take, as the priority line of the deploy matrix runs it, in the
        order of a matrix chunk and without the keys the matrix withholds.
    """
    entries = matrix.entries_of(
        modes=query.resolve_modes(query.ALL_MODES),
        whitelist=role,
        priority=role,
        lifecycles="",
        sweep=axes.resolve_sweep(""),
        network_input=network.resolve_network_input(""),
        vpn_mode=vpn.resolve_vpn_mode(""),
        distros=pools.resolve_distros(""),
        filesystems=pools.resolve_filesystems(""),
        architectures=pools.resolve_architectures(""),
    )
    return [
        {key: value for key, value in entry.items() if key not in matrix.DROPPED}
        for entry in sorted(entries, key=axes.sort_key)
        if entry["priority"] == "true"
    ]


def canonical(jobs: list[dict[str, str]]) -> str:
    """
    Args:
        jobs: a job list of :func:`job_list`.

    Returns:
        The one serialisation ``job-list.json`` holds and its hash is taken of.
    """
    return json.dumps(jobs, sort_keys=True, separators=(",", ":"))


def job_list_drift(path: Path, role: str) -> list[str]:
    """
    Args:
        path: the ``job-list.json`` artefact of a verify run.
        role: the role the run verified, placed in this core checkout.

    Returns:
        One ``jobs: …`` line naming the fix when *path* is missing or its
        sha256 differs from the one of the list this checkout computes.
    """
    if not path.is_file():
        return [
            (
                f"jobs: {path} is missing; download the job-list.json artefact "
                "of the verify run"
            )
        ]
    actual = sha256(path.read_bytes())  # nocheck: cache-read
    expected = sha256(canonical(job_list(role)).encode("utf-8"))
    if actual == expected:
        return []
    return [
        (
            f"jobs: sha256 {actual} of {path.name} differs from {expected}, the "
            f"job list core computes for {role} at this checkout; re-run the "
            f"verify on the core commit {PIN_FILE} pins"
        )
    ]
