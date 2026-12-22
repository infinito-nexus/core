from __future__ import annotations

import json
import zipfile
from typing import TYPE_CHECKING

from utils.annotations.suppress import marker_reason
from utils.cache import hosts
from utils.cache.artefacts import artefacts
from utils.cache.files import read_text
from utils.models.schema import (
    GITHUB_RELEASE,
    HUGGINGFACE,
    MOCK_PROVIDER,
    OLLAMA,
    REMOTE,
    UNWATCHED_RULE,
    binds,
    load,
)
from utils.roles.mapping import ROLE_FILE_META_MODELS
from utils.update import fetch
from utils.update.base import is_maintained
from utils.update.models import files as file_sources
from utils.update.models import registry
from utils.update.models.bump import pin_of

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import date
    from pathlib import Path

    from utils.cache.artefacts import Artefact
    from utils.models.schema import Model
    from utils.update.models.bump import Answer

FAILURES = (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile)
TOP_LEVEL_SKIPS = ("", " ", "#", "-")


def unwatched(role_dir: Path) -> set[str]:
    """
    Args:
        role_dir: a role directory.

    Returns:
        The keys of its manifest whose key line carries
        ``# nocheck: unwatched-model <reason>``.
    """
    path = role_dir / ROLE_FILE_META_MODELS
    if not path.is_file():
        return set()
    return {
        line.split(":", 1)[0]
        for line in read_text(str(path)).splitlines()
        if line[:1] not in TOP_LEVEL_SKIPS
        and marker_reason(line, UNWATCHED_RULE) is not None
    }


def watched() -> list[tuple[Model, list[Artefact]]]:
    """
    Returns:
        Every model the updater follows, with the artefacts bound to it: the
        models of maintained roles, without unwatched and mock models.

    Raises:
        ValueError: a manifest breaks the schema.
    """
    by_role: dict[str, list[Artefact]] = {}
    for item in artefacts():
        by_role.setdefault(item.role, []).append(item)
    found = []
    for role_dir in hosts.role_dirs():
        declared = load(role_dir)
        if not declared or not is_maintained(role_dir.parent, role_dir.name):
            continue
        skipped = unwatched(role_dir)
        for model in declared:
            if model.key in skipped or model.provider == MOCK_PROVIDER:
                continue
            bound = [i for i in by_role.get(role_dir.name, []) if binds(model, i.url)]
            found.append((model, bound))
    return found


def ident(model: Model) -> str:
    """
    Args:
        model: a declared model.

    Returns:
        ``<role>/<key>``, the model's name in reports and the answer cache.
    """
    return f"{model.role}/{model.key}"


def current_pins() -> dict[str, str]:
    """
    Returns:
        `ident` to `pin_of` of every watched model, read from the files only.
    """
    return {ident(model): pin_of(model, bound) for model, bound in watched()}


class Upstream:
    """
    Args:
        get: reads an https URL, with optional request headers.
    """

    def __init__(self, get: Callable[..., bytes]) -> None:
        self.get = get
        self._documents: dict[str, object] = {}

    def document(self, url: str) -> object:
        """
        Args:
            url: a JSON document several models share.

        Returns:
            The parsed document, fetched once per run.
        """
        if url not in self._documents:
            self._documents[url] = json.loads(self.get(url))
        return self._documents[url]


def ask(model: Model, bound: list[Artefact], upstream: Upstream, today: date) -> Answer:
    """
    Args:
        model: a watched model.
        bound: the artefacts bound to it.
        upstream: the source of every upstream answer.
        today: the day the updater runs.

    Returns:
        What upstream answers for the model's kind.
    """
    if model.kind == REMOTE:
        listed = upstream.document(registry.LITELLM_REGISTRY)
        return registry.remote(model, listed if isinstance(listed, dict) else {}, today)
    if model.kind == OLLAMA:
        return registry.ollama(model, upstream.get)
    if model.kind == HUGGINGFACE:
        return file_sources.huggingface(model, bound, upstream.get)
    if model.kind == GITHUB_RELEASE:
        return file_sources.github_release(model, bound, upstream.get)
    index = upstream.document(file_sources.ARGOS_INDEX)
    return file_sources.argos(model, bound, index, upstream.get)


def plan(
    today: date, get: Callable[..., bytes] = fetch.get
) -> tuple[dict[str, Answer], list[str]]:
    """
    Args:
        today: the day the updater runs.
        get: reads an https URL, with optional request headers.

    Returns:
        `ident` to the answer of every watched model upstream answered, and
        one line per model whose query failed; a failed model keeps its pins.
    """
    upstream = Upstream(get)
    answers: dict[str, Answer] = {}
    failures: list[str] = []
    for model, bound in watched():
        try:
            answers[ident(model)] = ask(model, bound, upstream, today)
        except FAILURES as error:
            failures.append(f"{ident(model)}: upstream query failed: {error}")
    return answers, failures
