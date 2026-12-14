from __future__ import annotations

import posixpath
from collections.abc import Mapping

from ansible.errors import AnsibleFilterError

from plugins.filter.litellm.local_model import local_models_pinned
from utils.cache import hosts
from utils.cache.artefact_urls import HUB
from utils.cache.artefacts import records
from utils.models.schema import (
    ARGOS,
    HUGGINGFACE,
    REMOTE,
    artefact_source,
    read,
)

STORE_ROLE = "svc-ai-models"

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
DIRECTIVE_KEYS = ("renderer", "parser", "parameters")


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
        **{name: serve[name] for name in DIRECTIVE_KEYS if name in serve},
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


def declared_local_models() -> list[dict]:
    """
    Returns:
        ``AI_LOCAL_MODELS`` as a deploy resolves it from the store role's
        manifest, against the upstream urls.
    """
    return ai_models(
        read(hosts.ROLES_DIR / STORE_ROLE) or {}, records(""), purpose="chat"
    )


class FilterModule:
    def filters(self):
        return {"ai_models": ai_models}
