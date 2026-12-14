from __future__ import annotations

import math
import posixpath
from collections.abc import Mapping

from ansible.errors import AnsibleFilterError

from plugins.filter.litellm.local_model import local_models_pinned
from utils.cache import hosts
from utils.cache.artefact_urls import HUB
from utils.cache.artefacts import records
from utils.models.schema import (
    ARCHES,
    ARGOS,
    HUGGINGFACE,
    PURPOSES,
    REMOTE,
    artefact_source,
    read,
)
from utils.sizes import docker_to_bytes

STORE_ROLE = "svc-ai-models"
MIB = 1024**2

REMOTE_KEYS = (
    "alias",
    "model",
    "provider",
    "api_base",
    "context",
    "traits",
    "response",
    "max_output_tokens",
)
PASSED_SERVE_KEYS = ("renderer", "parser", "parameters", "think")


def _declared(models) -> list[tuple[str, Mapping]]:
    if not isinstance(models, Mapping):
        raise AnsibleFilterError(
            f"ai_models: the models are a {type(models).__name__}, not a mapping"
        )
    broken = [
        str(key)
        for key, entry in models.items()
        if entry is not None and not isinstance(entry, Mapping)
    ]
    if broken:
        raise AnsibleFilterError(
            f"ai_models: {', '.join(broken)} are neither a model mapping nor null"
        )
    return [(str(key), entry) for key, entry in models.items() if entry is not None]


def _bound(entry: Mapping, record: Mapping) -> bool:
    kind, repo = artefact_source(str(record.get("upstream") or ""))
    return kind == entry.get("kind") and (kind == ARGOS or repo == entry.get("repo"))


def _local(key: str, entry: Mapping, artefacts: Mapping) -> dict:
    serve = entry.get("serve") or {}
    names = [
        name
        for name, record in artefacts.items()
        if _bound(entry, record)
        and posixpath.basename(str(record["upstream"])) == serve.get("file")
    ]
    if len(names) != 1:
        raise AnsibleFilterError(
            f"ai_models: {key} serves {serve.get('file')!r}, which {len(names)} "
            f"artefacts of {entry.get('repo')} carry instead of exactly one"
        )
    declaration = {
        "alias": entry.get("alias"),
        "name": serve.get("name"),
        "artefact": names[0],
        "repo": entry.get("repo"),
        "source": f"https://{HUB}/{entry.get('repo')}",
        "quant": serve.get("quant"),
        "file": serve.get("file"),
        **{name: serve[name] for name in PASSED_SERVE_KEYS if name in serve},
        **{name: entry[name] for name in ("context", "traits") if name in entry},
    }
    return local_models_pinned([declaration], artefacts)[0]


def ai_models(models, artefacts=None, kind=None, purpose=None) -> list[dict]:
    """
    Args:
        models: a role's ``models`` mapping as the config lookup merges it; a
            model an inventory set to null is dropped.
        artefacts: the ``cache_artefacts`` records, keyed by name; needed for
            a Hugging Face model that serves one file.
        kind: keep only models of this kind; None keeps every kind.
        purpose: keep only models of this purpose; None keeps every purpose.

    Returns:
        The models in declaration order: a remote model as the LiteLLM route
        declaration, a Hugging Face model serving one file as the pinned local
        model entry, any other model as its entry with its ``key``.

    Raises:
        AnsibleFilterError: the models are no mapping, or a served file has
            not exactly one artefact.
    """
    found: list[dict] = []
    for key, entry in _declared(models):
        if kind is not None and entry.get("kind") != kind:
            continue
        if purpose is not None and entry.get("purpose") != purpose:
            continue
        if entry.get("kind") == REMOTE:
            found.append({name: entry[name] for name in REMOTE_KEYS if name in entry})
        elif entry.get("kind") == HUGGINGFACE and (entry.get("serve") or {}).get(
            "file"
        ):
            found.append(_local(key, entry, artefacts or {}))
        else:
            found.append({"key": key, **entry})
    return found


def _ram_mb(entry: Mapping, artefacts: Mapping) -> int:
    declared = (entry.get("requires") or {}).get("ram_mb")
    if declared:
        return int(declared)
    size = sum(
        int(record.get("bytes") or 0)
        for record in artefacts.values()
        if _bound(entry, record)
    )
    return math.ceil(size / MIB)


def _fits(entry: Mapping, arch: str, accels: set[str]) -> bool:
    requires = entry.get("requires") or {}
    arches, wanted = requires.get("arch") or [], set(requires.get("accel") or [])
    return (not arches or arch in arches) and (not wanted or bool(wanted & accels))


def _budget_mb(memory_mb, mem_limit) -> int:
    budget = int(memory_mb)
    if mem_limit:
        budget = min(budget, docker_to_bytes(mem_limit) // MIB)
    return budget


def ai_models_for_host(
    models,
    arch,
    memory_mb,
    accel=None,
    mem_limit=None,
    artefacts=None,
    pick=None,
) -> dict:
    """
    Args:
        models: the candidate models, key to entry, as `ai_models` takes them.
        arch: the host architecture as an OCI token, one of ``ARCHES``.
        memory_mb: the host memory in MiB.
        accel: the host's accelerators beyond ``cpu``, such as ``cuda``.
        mem_limit: the serving container's ``mem_limit``; the smaller of it and
            the host memory is the budget.
        artefacts: the ``cache_artefacts`` records; a model without
            ``requires.ram_mb`` needs the size of the files bound to it.
        pick: the inventory's list of model keys; a nonempty list replaces
            the pick, in its own order.

    Returns:
        Key to entry of the local models that fit, best rank first per
        purpose: a model whose architecture and accelerator fit is taken
        while the memory of every model taken so far stays within the budget.
        Remote models and models ranked for no purpose of their own are never
        picked.

    Raises:
        AnsibleFilterError: an unknown architecture, or a picked key no model
            declares.
    """
    declared = dict(_declared(models))
    if pick:
        unknown = [str(key) for key in pick if key not in declared]
        if unknown:
            raise AnsibleFilterError(
                f"ai_models_for_host: {', '.join(unknown)} are no declared model"
            )
        return {key: declared[key] for key in pick}
    if arch not in ARCHES:
        raise AnsibleFilterError(
            f"ai_models_for_host: architecture {arch!r} is not one of "
            f"{', '.join(ARCHES)}"
        )
    budget, accels = _budget_mb(memory_mb, mem_limit), {"cpu", *(accel or [])}
    chosen: dict = {}
    used = 0
    for purpose in PURPOSES:
        fitting = sorted(
            (entry["rank"][purpose], key, _ram_mb(entry, artefacts or {}))
            for key, entry in declared.items()
            if entry.get("kind") != REMOTE
            and entry.get("purpose") == purpose
            and purpose in (entry.get("rank") or {})
            and _fits(entry, arch, accels)
        )
        for _, key, ram in fitting:
            if used + ram <= budget:
                chosen[key] = declared[key]
                used += ram
    return chosen


def declared_local_models() -> list[dict]:
    """
    Returns:
        Every local chat model of the store role's manifest, the candidates
        ``ai_models_for_host`` picks ``AI_LOCAL_MODELS`` from, as a deploy
        resolves them against the upstream urls.
    """
    return ai_models(
        read(hosts.ROLES_DIR / STORE_ROLE) or {}, records(""), purpose="chat"
    )


class FilterModule:
    def filters(self):
        return {"ai_models": ai_models, "ai_models_for_host": ai_models_for_host}
