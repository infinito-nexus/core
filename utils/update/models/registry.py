from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import TYPE_CHECKING

from utils.models.schema import registry_key
from utils.update.level import bump_level
from utils.update.models.bump import (
    MAJOR,
    PATCH,
    Answer,
    Bump,
    bumped,
    numbers,
    same_major,
    semver_of,
    template,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from utils.models.schema import Model

LITELLM_REGISTRY = (
    "https://raw.githubusercontent.com/BerriAI/litellm/main/"
    "model_prices_and_context_window.json"
)
OLLAMA_MANIFEST = "https://registry.ollama.ai/v2/{name}/manifests/{tag}"
OLLAMA_ACCEPT = {"Accept": "application/vnd.docker.distribution.manifest.v2+json"}
OLLAMA_LIBRARY = "library"
OLLAMA_DEFAULT_TAG = "latest"
SHA256_PREFIX = "sha256:"
DEPRECATION_WINDOW_DAYS = 60


def retiring(entry: Mapping, today: date) -> date | None:
    """
    Args:
        entry: one model of the LiteLLM registry.
        today: the day the updater runs.

    Returns:
        Its ``deprecation_date`` when that lies at most
        ``DEPRECATION_WINDOW_DAYS`` ahead or has passed; None otherwise.
    """
    try:
        when = date.fromisoformat(str(entry.get("deprecation_date") or ""))
    except ValueError:
        return None
    return when if when - today <= timedelta(days=DEPRECATION_WINDOW_DAYS) else None


def successors(
    model: Model, key: str, mode: object, registry: Mapping, today: date
) -> list[str]:
    """
    Args:
        model: a remote model.
        key: its LiteLLM registry id.
        mode: the registry ``mode`` of that id.
        registry: the LiteLLM registry.
        today: the day the updater runs.

    Returns:
        Every registry id newer than *key* of the same provider, mode and
        family (the id with its numbers masked), not retiring itself, oldest
        first. A dated snapshot masks differently and never qualifies.
    """
    found = [
        name
        for name, entry in registry.items()
        if isinstance(entry, dict)
        and entry.get("litellm_provider") == model.provider
        and entry.get("mode") == mode
        and template(name) == template(key)
        and numbers(name) > numbers(key)
        and retiring(entry, today) is None
    ]
    return sorted(found, key=numbers)


def _move(model: Model, key: str, name: str, level: str) -> Bump:
    moved = model.model[: len(model.model) - len(key)] + name
    manifest: dict = {"model": moved, "version": semver_of(name)}
    if model.alias == model.model:
        manifest["alias"] = moved
    if model.deprecates:
        manifest["deprecates"] = None
    return Bump(model.role, model.key, level, manifest, {}, f"{model.model} -> {moved}")


def remote(model: Model, registry: Mapping, today: date) -> Answer:
    """
    Args:
        model: a remote model the updater watches.
        registry: the LiteLLM registry.
        today: the day the updater runs.

    Returns:
        The newest successor of the same generation as an ordinary bump, or,
        without one, the retirement date recorded when it is near; the newest
        successor of a later generation as a separate major bump.
    """
    key = registry_key(model)
    entry = registry.get(key)
    if not isinstance(entry, dict):
        line = f"{model.role}/{model.key}: {key} is not in the LiteLLM registry"
        return Answer(model.model, reports=(line,))
    names = successors(model, key, entry.get("mode"), registry, today)
    same = [name for name in names if same_major(key, name)]
    bumps: list[Bump] = []
    if same:
        bumps.append(_move(model, key, same[-1], bump_level(key, same[-1])))
    else:
        when = retiring(entry, today)
        if when and when != model.deprecates:
            note = f"{model.model} retires on {when}"
            manifest = {"deprecates": when.isoformat()}
            bumps.append(Bump(model.role, model.key, PATCH, manifest, {}, note))
    if names and names[-1] not in same:
        bumps.append(_move(model, key, names[-1], MAJOR))
    return Answer(model.model, newer=names[-1] if names else "", bumps=tuple(bumps))


def ollama(model: Model, get: Callable[..., bytes]) -> Answer:
    """
    Args:
        model: an Ollama registry model the updater watches.
        get: reads an https URL, with optional request headers.

    Returns:
        A patch bump to the manifest digest the tag points at now, when the
        tag moved off the pinned one.
    """
    name, _, tag = model.tag.partition(":")
    path = name if "/" in name else f"{OLLAMA_LIBRARY}/{name}"
    url = OLLAMA_MANIFEST.format(name=path, tag=tag or OLLAMA_DEFAULT_TAG)
    digest = SHA256_PREFIX + hashlib.sha256(get(url, OLLAMA_ACCEPT)).hexdigest()
    if digest == model.digest:
        return Answer(model.digest)
    manifest = {"digest": digest, "version": bumped(model.version, PATCH)}
    note = f"{model.tag} {model.digest} -> {digest}"
    bump = Bump(model.role, model.key, PATCH, manifest, {}, note)
    return Answer(model.digest, newer=digest, bumps=(bump,))
