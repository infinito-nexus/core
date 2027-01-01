from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.kubernetes.servers import answers, lost_servers
from utils.kubernetes.stack import in_bytes
from utils.kubernetes.status import NOWHERE
from utils.sizes import to_bytes

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

CLOSED = ("NoSchedule", "NoExecute")


def _takes_pods(server: Mapping[str, Any]) -> bool:
    closed = any(
        taint["effect"] in CLOSED for taint in server["spec"].get("taints") or ()
    )
    return answers(server) and not closed


def lost_places(items: Sequence[Mapping[str, Any]], instances: int) -> list[str]:
    """
    Args:
        items: the servers and the storage classes, as the cluster lists them.
        instances: how many instances the engine has, each on a server of its own.

    Returns:
        The names of the servers that do not answer, and ``NOWHERE`` when
        too few of them answer: a pod the cluster made anew for one of the
        instances waits for a server then.
    """
    able = [item for item in items if item["kind"] == "Node" and answers(item)]
    waits = [NOWHERE] if len(able) < instances else []
    return [*waits, *lost_servers(items)]


def cluster_gaps(
    items: Sequence[Mapping[str, Any]],
    instances: int,
    storage_class: str,
    held: Sequence[Mapping[str, Any]],
) -> list[str]:
    """
    Args:
        items: the servers and the storage classes, as the cluster lists them.
        instances: how many instances the engine has, each on a server of its own.
        storage_class: the class of their volumes.
        held: the clusters of the engine that exist already. Their instances
            have their servers, so only a majority of these has to answer.

    Returns:
        A line for each reason why the cluster cannot run the engine.
    """
    servers = [item for item in items if item["kind"] == "Node"]
    classes = {
        item["metadata"]["name"] for item in items if item["kind"] == "StorageClass"
    }
    fits, wanted, needed = (
        (answers, "answer", instances // 2 + 1)
        if held
        else (_takes_pods, "take pods", instances)
    )
    able = sorted(item["metadata"]["name"] for item in servers if fits(item))
    lines = []
    if len(able) < needed:
        lines.append(
            f"the engine needs {needed} servers that {wanted}, and the cluster "
            f"has {len(able)}: {', '.join(able)}"
        )
    if storage_class not in classes:
        lines.append(f"the cluster has no storage class {storage_class}")
    return lines


def volume_gaps(
    items: Sequence[Mapping[str, Any]],
    storage: str,
    storage_class: str,
    held: Sequence[Mapping[str, Any]],
) -> list[str]:
    """
    Args:
        items: the servers and the storage classes, as the cluster lists them.
        storage: the size each instance gets.
        storage_class: the class of its volume.
        held: the clusters of the engine that exist already.

    Returns:
        A line for each cluster whose volumes cannot become what the settings
        ask for. The operator would take the settings, fail to change the
        volumes and never become ready again.
    """
    growing = {
        item["metadata"]["name"]
        for item in items
        if item["kind"] == "StorageClass" and item.get("allowVolumeExpansion")
    }
    asked, lines = to_bytes(storage), []
    for item in held:
        volume = item["spec"]["storage"]
        has, own = in_bytes(volume["size"]), volume["storageClass"]
        same = asked == has and storage_class == own
        grown = asked > has and storage_class == own and own in growing
        if not same and not grown:
            lines.append(
                f"the volumes of {item['metadata']['name']} have "
                f"{has / 10**9:.4g}GB in the class {own}, and the cluster cannot turn "
                f"them into {asked / 10**9:.4g}GB in the class {storage_class}"
            )
    return lines


def name_gaps(name: str, held: Sequence[str]) -> list[str]:
    """
    Args:
        name: the name of the cluster in the settings of the role.
        held: the names of the clusters that exist already.

    Returns:
        A line for each cluster when none has that name. Its instances would
        lose their network rules, and the apps would get a new cluster without
        their data.
    """
    names = sorted(held)
    if name in names:
        return []
    return [
        f"the cluster {found} holds the data, and the settings name it {name}"
        for found in names
    ]


def major(version: str) -> str:
    """
    Args:
        version: a version of an engine, the tag of an image or its whole name,
            with or without a digest.

    Returns:
        Its first number.
    """
    tag = str(version).partition("@")[0].rpartition(":")[2]
    return tag.partition("-")[0].partition(".")[0]


def release_gaps(
    version: str, tag: str, held: Sequence[str], product: str
) -> list[str]:
    """
    Args:
        version: the release line of the role, which all modes share.
        tag: the tag of the image the cluster runs.
        held: the images of the clusters that exist already.
        product: the name of the engine.

    Returns:
        A line for each reason not to deploy: the image belongs to another
        release line, or a cluster already holds data of another one.
    """
    wanted = major(version)
    lines = []
    if major(tag) != wanted:
        lines.append(
            f"the image {tag} is {product} {major(tag)}, and the role runs {wanted}"
        )
    lines.extend(
        f"the cluster holds data of {product} {found}, and the role runs {wanted}"
        for found in sorted(set(map(major, held)))
        if found != wanted
    )
    return lines
