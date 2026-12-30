from __future__ import annotations

import json
import re
from typing import Any

HAS_DATA = ("current", "upgrade")
NODE_ID = re.compile(r"^\s*node\.id\s*==\s*(\S+)\s*$")


def image_major(image: str) -> int:
    """Args:
        image: an image reference, with or without a digest.

    Returns:
        The major its tag starts with, 0 when the tag names none.
    """
    name, _, tag = image.split("@", maxsplit=1)[0].rpartition("/")[2].partition(":")
    major = re.match(r"\d+", tag) if name else None
    return int(major.group()) if major else 0


def _holders(
    clusters: list[dict[str, Any]],
    target: int,
    shared_path: str,
    ids: dict[str, str],
) -> list[dict[str, Any]]:
    """Args:
        clusters: one registered ``cluster.py detect`` result per directory.
        target: the pinned major.
        shared_path: the directory every node mounts, empty without one.
        ids: inventory host to swarm node id.

    Returns:
        One entry per place with data. A node's own volume hides the shared
        directory on that node, and the shared directory counts once.
    """
    places: dict[tuple[str, str], dict[str, Any]] = {}
    served: set[str] = set()
    read = [result for result in clusters if not result.get("skipped")]
    for result in sorted(
        read, key=lambda r: r["_dedicated_directory"]["_dedicated_place"][1] == "nfs"
    ):
        plan = json.loads(result["stdout"])
        directory = result["_dedicated_directory"]
        host = directory["_dedicated_place"][0]["_dedicated_node"]
        if plan["state"] not in HAS_DATA or host in served:
            continue
        served.add(host)
        path = directory["stat"]["path"]
        shared = bool(shared_path) and path == shared_path
        place = places.setdefault(
            ("", path) if shared else (host, path),
            {
                "path": path,
                "shared": shared,
                "plan": plan,
                "major": target if plan["state"] == "current" else plan["major"],
                "hosts": [],
                "ids": [],
            },
        )
        place["hosts"].append(host)
        place["ids"].append(ids.get(host, ""))
    return list(places.values())


def _pin(service: dict[str, Any]) -> tuple[str, str]:
    """Args:
        service: the inspected service, empty when there is none.

    Returns:
        The constraint that binds the service to one node and the id in it,
        both empty without one.
    """
    template = service.get("Spec", {}).get("TaskTemplate", {})
    for constraint in (template.get("Placement") or {}).get("Constraints") or []:
        pinned = NODE_ID.match(constraint)
        if pinned:
            return constraint, pinned.group(1)
    return "", ""


def _lost_pin(
    service: dict[str, Any], ids: dict[str, str], names: dict[str, str]
) -> str:
    """Args:
        service: the inspected service, empty when there is none.
        ids: inventory host to swarm node id.
        names: swarm node id to host name.

    Returns:
        The constraint of the service when it names a node that left the
        swarm, or one whose host name an inventory node has under another id:
        a node that joins again gets a new id. Empty otherwise.
    """
    constraint, node = _pin(service)
    known = {names[node_id] for node_id in ids.values() if node_id in names}
    if node in ids.values() or (node in names and names[node] not in known):
        return ""
    return constraint


def _live(
    tasks: list[str], service: dict[str, Any], names: dict[str, str], lost: str
) -> dict[str, str]:
    """Args:
        tasks: "node-id image state" of every task the service should run.
        service: the inspected service, empty when there is none.
        names: swarm node id to host name.
        lost: what _lost_pin() answers; no server can run there any more.

    Returns:
        "id", "name" and "image" of the node the service runs on, or is
        pinned to while it is down. Empty when neither is known.
    """
    spec = service.get("Spec", {}).get("TaskTemplate", {})
    for task in tasks:
        node, image, state = task.split(maxsplit=2)
        if state.startswith("Running"):
            return {"id": node, "name": names.get(node, node), "image": image}
    node = _pin(service)[1]
    if node and not lost:
        image = spec["ContainerSpec"]["Image"]
        return {"id": node, "name": names.get(node, node), "image": image}
    return {}


def _swarm_nodes(
    swarm: dict[str, Any] | None,
) -> tuple[dict[str, str], dict[str, str], dict[str, str], str]:
    """Args:
        swarm: what dedicated_postgres_place() takes as "swarm".

    Returns:
        Inventory host to node id, node id to host name, what _live() answers
        and what _lost_pin() answers.
    """
    if not swarm:
        return {}, {}, {}, ""
    ids = {r["_dedicated_node"]: r["stdout"].strip() for r in swarm["node_ids"]}
    names = dict(line.split(maxsplit=1) for line in swarm["nodes"])
    lost = _lost_pin(swarm["service"], ids, names)
    return ids, names, _live(swarm["tasks"], swarm["service"], names, lost), lost


def _here(holders: list[dict[str, Any]], live: dict[str, str]) -> list[dict[str, Any]]:
    """Args:
        holders: what _holders() found.
        live: what _live() found.

    Returns:
        The places the server in "live" can have its data in.
    """
    own = [h for h in holders if live and live["id"] in h["ids"]]
    return own or [h for h in holders if live and h["shared"]]


def _outside(image: str, target: int) -> dict[str, Any]:
    """Args:
        image: the image of a server on a node outside the inventory.
        target: the pinned major.

    Returns:
        "state" and "major" of the data of that server.
    """
    major = image_major(image)
    if not major:
        state = "unseen"
    elif major == target:
        state = "current"
    else:
        state = "upgrade" if major < target else "newer"
    return {"state": state, "major": major}


def _place(chosen: list[dict[str, Any]], live: dict[str, str]) -> dict[str, Any]:
    """Args:
        chosen: the places of one major the data can lie in.
        live: what _live() found.

    Returns:
        "state" and "major" of the data and, when it lies in one place alone,
        its "host", "path", "plan" and "node".
    """
    first = chosen[0]
    known = {"state": first["plan"]["state"], "major": first["major"]}
    if len(chosen) > 1:
        return known
    at = first["ids"].index(live["id"]) if live.get("id") in first["ids"] else 0
    return {
        **known,
        "host": first["hosts"][at],
        "path": first["path"],
        "plan": first["plan"],
        "node": "" if first["shared"] else first["ids"][at],
    }


def _decide(
    chosen: list[dict[str, Any]], live: dict[str, str], lost: str, unasked: list[str]
) -> dict[str, Any]:
    """Args:
        chosen: the places the data can lie in.
        live: what _live() found.
        lost: what _lost_pin() answers.
        unasked: the swarm nodes nobody looked at, empty without a service.

    Returns:
        "state" and what _place() knows, empty without data.
    """
    known = bool(live) or any(h["shared"] for h in chosen)
    if lost and not known:
        return {"state": "unseen"}
    if len({h["major"] for h in chosen}) > 1:
        return {"state": "split"}
    if unasked and not known:
        return {"state": "unseen"}
    return _place(chosen, live) if chosen else {}


def dedicated_postgres_place(
    clusters: list[dict[str, Any]],
    target: int,
    shared_path: str = "",
    swarm: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Args:
        clusters: one registered ``cluster.py detect`` result per directory.
        target: the pinned major.
        shared_path: the directory every node mounts, empty without one.
        swarm: ``None`` outside a swarm. "node_ids" holds one registered
            result per inventory node with its swarm id, "nodes" lists
            "node-id host name" of every node of the swarm, "tasks" lists
            "node-id image state" of every task the service should run and
            "service" is the inspected service, empty when there is none.

    Returns:
        "state": "fresh" without data, "current" or "upgrade" for the major
        that wrote it, "newer" when a node outside the inventory runs a newer
        one, "split" when nothing tells which of several majors counts and
        "unseen" when a node outside the inventory, or one the service is
        bound to and that is gone, may hold the data.
        "major" is the one that wrote the data. "host", "path" and "plan"
        name its place, empty when several nodes hold that major or none of
        the inventory does. "node" is the swarm node id the data is bound to,
        "live" the node the service runs on, "outside" whether that one is
        missing in the inventory, "places" every place with data as text,
        "strangers" the swarm nodes nobody looked at and "lost_pin" the
        constraint that binds the service to a node that is gone.
    """
    ids, names, live, lost = _swarm_nodes(swarm)
    holders = _holders(clusters, target, shared_path, ids)
    outside = bool(live) and live["id"] not in ids.values()
    strangers = sorted(set(names) - set(ids.values()))
    answer = {
        "state": "fresh",
        "major": target,
        "host": "",
        "path": "",
        "plan": {},
        "node": "",
        "live": live,
        "outside": outside,
        "places": [
            f"PostgreSQL {h['major']} in {h['path']} on {', '.join(h['hosts'])}"
            for h in holders
        ],
        "strangers": [names[node] for node in strangers],
        "lost_pin": lost,
    }
    here = _here(holders, live)
    if outside and not here:
        return {**answer, **_outside(live["image"], target), "node": live["id"]}

    unasked = strangers if swarm and swarm["service"] else []
    return {**answer, **_decide(here or holders, live, lost, unasked)}


class FilterModule:
    def filters(self):
        return {
            "dedicated_postgres_place": dedicated_postgres_place,
            "image_major": image_major,
        }
