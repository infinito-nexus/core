from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleFilterError


def _records(name: str, live: Any) -> list[dict[str, Any]]:
    if not isinstance(live, list) or not all(
        isinstance(record, dict) and record.get("id") for record in live
    ):
        raise AnsibleFilterError(
            f"stalwart {name}: a list of records with an id is required, got {live!r}"
        )
    return live


def _upsert(live: list[dict[str, Any]], wanted: dict[str, Any]) -> dict[str, Any]:
    if not live:
        return {"create": {"a": wanted}}
    changed = {key: value for key, value in wanted.items() if live[0].get(key) != value}
    return {"update": {live[0]["id"]: changed}} if changed else {}


def _tracer_set(live: list[dict[str, Any]], wanted: dict[str, Any]) -> dict[str, Any]:
    console = [record for record in live if record.get("@type") == wanted["@type"]]
    files = [record for record in live if record.get("@type") == "Log"]
    obsolete = [record["id"] for record in files + console[1:]]
    return _upsert(console, wanted) | ({"destroy": obsolete} if obsolete else {})


def _level_set(live: list[dict[str, Any]], wanted: dict[str, Any]) -> dict[str, Any]:
    known = {record.get("event") for record in live}
    level = {"level": wanted["level"]}
    changes = {
        "create": {
            f"e{index}": {"event": event} | level
            for index, event in enumerate(wanted["events"])
            if event not in known
        },
        "update": {
            record["id"]: level
            for record in live
            if record.get("event") in wanted["events"]
            and record.get("level") != wanted["level"]
        },
    }
    return {method: change for method, change in changes.items() if change}


def stalwart_tracing_plan(
    tracers: Any, levels: Any, tracer: dict[str, Any], level: dict[str, Any]
) -> list[list[Any]]:
    """
    Args:
        tracers: the ``list`` of a live ``x:Tracer/get``.
        levels: the ``list`` of a live ``x:EventTracingLevel/get``.
        tracer: the one ``Stdout`` tracer Stalwart must run.
        level: the ``events`` and the ``level`` each of them must be logged at.

    Returns:
        The JMAP method calls that leave ``tracer`` as the only ``Stdout``
        tracer, no ``Log`` tracer and every one of ``events`` at ``level``;
        ``[]`` when the live records already say so. Tracers of other types
        and levels of other events are left alone.

    Raises:
        AnsibleFilterError: ``tracers`` or ``levels`` is no list of records
            with an id.
    """
    return [
        [f"x:{name}/set", arguments, name]
        for name, arguments in (
            ("Tracer", _tracer_set(_records("Tracer", tracers), tracer)),
            (
                "EventTracingLevel",
                _level_set(_records("EventTracingLevel", levels), level),
            ),
        )
        if arguments
    ]


class FilterModule:
    def filters(self):
        return {"stalwart_tracing_plan": stalwart_tracing_plan}
