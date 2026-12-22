from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from utils.cache.artefact_urls import ARGOS_NET, GITHUB, HUB, HUB_KINDS, path_segments
from utils.cache.hosts import role_dirs
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_MODELS

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

REMOTE = "remote"
HUGGINGFACE = "huggingface"
ARGOS = "argos"
GITHUB_RELEASE = "github_release"
OLLAMA = "ollama"
KINDS = (REMOTE, HUGGINGFACE, ARGOS, GITHUB_RELEASE, OLLAMA)
FILE_KINDS = frozenset({HUGGINGFACE, ARGOS, GITHUB_RELEASE})
PURPOSES = ("chat", "embed", "stt", "tts", "translate", "route", "extract", "segment")
ARCHES = ("amd64", "arm64")
ACCELERATORS = ("cpu", "cuda", "rocm", "vulkan")
MOCK_PROVIDER = "mock"
UNWATCHED_RULE = "unwatched-model"

COMMON_KEYS = ("kind", "purpose", "version", "requires", "rank")
OPTIONAL_KEYS = ("family", "alias", "context", "traits", "serve", "deprecates")
KIND_KEYS = {
    REMOTE: ("provider", "model", "api_base", "response", "max_output_tokens"),
    HUGGINGFACE: ("repo",),
    ARGOS: (),
    GITHUB_RELEASE: ("repo",),
    OLLAMA: ("tag", "digest"),
}
KIND_REQUIRED = {
    REMOTE: ("provider", "family"),
    HUGGINGFACE: ("repo",),
    ARGOS: (),
    GITHUB_RELEASE: ("repo",),
    OLLAMA: ("tag", "digest"),
}
REQUIRES_KEYS = ("arch", "ram_mb", "accel")
SERVE_KEYS = ("name", "file", "quant", "renderer", "parser", "parameters", "think")
PIN_KEYS = ("revision", "sha256", "model", "digest")

VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
KEY = re.compile(r"[a-z0-9][a-z0-9_-]*")
REPO = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")


@dataclass(frozen=True)
class Requires:
    """
    Args:
        arch: the architectures the model runs on; empty for any.
        ram_mb: the memory it needs in MiB; None to derive it from its files.
        accel: the accelerators it runs on; empty for any.
    """

    arch: tuple[str, ...] = ()
    ram_mb: int | None = None
    accel: tuple[str, ...] = ()


@dataclass(frozen=True)
class Model:
    """
    Args:
        key: the mapping key in ``meta/models.yml``, unique per role.
        role: the role that declares it.
        kind: one of ``KINDS``.
        purpose: one of ``PURPOSES``.
        version: the semver ``MAJOR.MINOR.PATCH``; major is the generation,
            minor the point release, patch a new revision or digest.
        requires: the hardware the model needs.
        rank: purpose to rank, lower first.
        family: the family the updater never leaves; a Hugging Face model's
            family is its repository.
        provider: the provider of a remote model.
        model: the provider's model id of a remote model.
        repo: ``<owner>/<repo>`` of a Hugging Face or GitHub release model.
        alias: the name consumers call it by.
        tag: the Ollama registry tag.
        digest: the Ollama manifest digest ``sha256:<hex>``.
        context: the context window in tokens; 0 when undeclared.
        deprecates: the provider's retirement date, None when unknown.
        traits: router traits.
        serve: backend options of the serving role.
        api_base: the endpoint of a remote model, empty for the default.
        response: the canned answer of a mock.
        max_output_tokens: the remote route's output bound, 0 for none.
    """

    key: str
    role: str
    kind: str
    purpose: str
    version: str
    requires: Requires
    rank: Mapping[str, int]
    family: str = ""
    provider: str = ""
    model: str = ""
    repo: str = ""
    alias: str = ""
    tag: str = ""
    digest: str = ""
    context: int = 0
    deprecates: date | None = None
    traits: Mapping = field(default_factory=dict)
    serve: Mapping = field(default_factory=dict)
    api_base: str = ""
    response: str = ""
    max_output_tokens: int = 0


def _positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _iso_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _unknown(where: str, entry: Mapping, allowed: Iterable[str]) -> list[str]:
    return [
        f"{where}key {key!r} is not one of {', '.join(sorted(allowed))}"
        for key in sorted(set(entry) - set(allowed), key=str)
    ]


def _requires_problems(requires: object) -> list[str]:
    if not isinstance(requires, dict):
        return ["requires is not a mapping"]
    found = _unknown("requires: ", requires, REQUIRES_KEYS)
    for name, choices in (("arch", ARCHES), ("accel", ACCELERATORS)):
        values = requires.get(name, [])
        if not isinstance(values, list) or not all(
            value in choices for value in values
        ):
            found.append(f"requires.{name} is not a list of {', '.join(choices)}")
    if "ram_mb" in requires and not _positive_int(requires["ram_mb"]):
        found.append("requires.ram_mb is not a positive integer")
    return found


def _rank_problems(rank: object, purpose: object) -> list[str]:
    if not isinstance(rank, dict) or not rank:
        return ["rank is not a mapping of purpose to rank"]
    found = _unknown("rank: ", rank, PURPOSES)
    found.extend(
        f"rank.{name} is not a positive integer"
        for name, value in rank.items()
        if not _positive_int(value)
    )
    if purpose not in rank:
        found.append(f"rank names no rank for its own purpose {purpose!r}")
    return found


def _kind_problems(kind: str, entry: Mapping) -> list[str]:
    found = [
        f"a {kind} model declares no {key}"
        for key in KIND_REQUIRED[kind]
        if not str(entry.get(key) or "").strip()
    ]
    if kind == REMOTE:
        needed = "response" if entry.get("provider") == MOCK_PROVIDER else "model"
        if not str(entry.get(needed) or "").strip():
            found.append(f"a {entry.get('provider')} remote model declares no {needed}")
    if kind in (HUGGINGFACE, GITHUB_RELEASE) and not REPO.fullmatch(
        str(entry.get("repo") or "")
    ):
        found.append(f"repo {entry.get('repo')!r} is not <owner>/<repo>")
    if kind == OLLAMA and not DIGEST.fullmatch(str(entry.get("digest") or "")):
        found.append("digest is not sha256:<64 lowercase hex digits>")
    return found


def _value_problems(entry: Mapping) -> list[str]:
    found: list[str] = []
    if not VERSION.fullmatch(str(entry.get("version") or "")):
        found.append(f"version {entry.get('version')!r} is not MAJOR.MINOR.PATCH")
    if "context" in entry and not _positive_int(entry["context"]):
        found.append("context is not a positive integer")
    if "deprecates" in entry and _iso_date(entry["deprecates"]) is None:
        found.append(f"deprecates {entry['deprecates']!r} is not a YYYY-MM-DD date")
    serve = entry.get("serve", {})
    if not isinstance(serve, dict):
        found.append("serve is not a mapping")
    else:
        found.extend(_unknown("serve: ", serve, SERVE_KEYS))
    if not isinstance(entry.get("traits", {}), dict):
        found.append("traits is not a mapping")
    return found


def entry_problems(key: object, entry: object) -> list[str]:
    """
    Args:
        key: the mapping key of the entry.
        entry: one value of ``meta/models.yml``.

    Returns:
        Every way the entry breaks the manifest schema; empty when none.
    """
    if not isinstance(entry, dict):
        return [f"the entry is a {type(entry).__name__}, not a mapping"]
    found = (
        [] if KEY.fullmatch(str(key)) else [f"key {key!r} does not match {KEY.pattern}"]
    )
    kind, purpose = entry.get("kind"), entry.get("purpose")
    if kind not in KINDS:
        return [*found, f"kind {kind!r} is not one of {', '.join(KINDS)}"]
    if purpose not in PURPOSES:
        found.append(f"purpose {purpose!r} is not one of {', '.join(PURPOSES)}")
    found.extend(f"{name} is missing" for name in COMMON_KEYS if name not in entry)
    found.extend(_unknown("", entry, (*COMMON_KEYS, *OPTIONAL_KEYS, *KIND_KEYS[kind])))
    found.extend(_kind_problems(kind, entry))
    found.extend(_requires_problems(entry.get("requires", {})))
    found.extend(_rank_problems(entry.get("rank"), purpose))
    found.extend(_value_problems(entry))
    return found


def read(role_dir: Path) -> object:
    """
    Args:
        role_dir: the role directory.

    Returns:
        The parsed ``meta/models.yml``, or None where the role has none.
    """
    return load_yaml_any(role_dir / ROLE_FILE_META_MODELS, default_if_missing=None)


def role_problems(role_dir: Path) -> list[str]:
    """
    Args:
        role_dir: the role directory.

    Returns:
        Every schema breach of the role's manifest, one ``<role>/<key>: <problem>``
        line each.
    """
    data = read(role_dir)
    if data is None:
        return []
    if not isinstance(data, dict):
        return [f"{role_dir.name}: {ROLE_FILE_META_MODELS} is not a mapping"]
    return [
        f"{role_dir.name}/{key}: {problem}"
        for key, entry in data.items()
        for problem in entry_problems(key, entry)
    ]


def model_of(key: str, entry: Mapping, role: str = "") -> Model:
    """
    Args:
        key: the mapping key.
        entry: an entry ``entry_problems`` accepts.
        role: the declaring role.

    Returns:
        The entry as a `Model`.
    """
    requires = entry.get("requires") or {}
    return Model(
        key=key,
        role=role,
        kind=str(entry["kind"]),
        purpose=str(entry["purpose"]),
        version=str(entry["version"]),
        requires=Requires(
            arch=tuple(requires.get("arch") or ()),
            ram_mb=requires.get("ram_mb"),
            accel=tuple(requires.get("accel") or ()),
        ),
        rank=dict(entry.get("rank") or {}),
        family=str(entry.get("family") or entry.get("repo") or ""),
        provider=str(entry.get("provider") or ""),
        model=str(entry.get("model") or ""),
        repo=str(entry.get("repo") or ""),
        alias=str(entry.get("alias") or ""),
        tag=str(entry.get("tag") or ""),
        digest=str(entry.get("digest") or ""),
        context=int(entry.get("context") or 0),
        deprecates=_iso_date(entry["deprecates"]) if "deprecates" in entry else None,
        traits=dict(entry.get("traits") or {}),
        serve=dict(entry.get("serve") or {}),
        api_base=str(entry.get("api_base") or ""),
        response=str(entry.get("response") or ""),
        max_output_tokens=int(entry.get("max_output_tokens") or 0),
    )


def load(role_dir: Path) -> list[Model]:
    """
    Args:
        role_dir: the role directory.

    Returns:
        The role's models in declaration order; empty without a manifest.

    Raises:
        ValueError: the manifest breaks the schema; every breach is named.
    """
    broken = role_problems(role_dir)
    if broken:
        raise ValueError("models breaking the manifest schema: " + "; ".join(broken))
    data = read(role_dir) or {}
    return [model_of(str(key), entry, role_dir.name) for key, entry in data.items()]


def models() -> list[Model]:
    """
    Returns:
        Every role's models, roles sorted, each in declaration order.

    Raises:
        ValueError: a manifest breaks the schema.
    """
    return [model for role_dir in role_dirs() for model in load(role_dir)]


def artefact_source(url: str) -> tuple[str, str]:
    """
    Args:
        url: the upstream url of a ``cache.artefacts`` entry.

    Returns:
        ``(kind, repo)`` the url belongs to: the Hugging Face or GitHub
        ``<owner>/<repo>``, or ``argos`` with an empty repo; ``("", "")`` for
        any other url.
    """
    parts = urlsplit(url)
    segments = path_segments(parts.path)
    if parts.hostname == HUB and len(segments) >= 2:
        head = 3 if segments[0] in HUB_KINDS else 2
        return HUGGINGFACE, "/".join(segments[:head])
    if parts.hostname == GITHUB and segments[2:4] == ["releases", "download"]:
        return GITHUB_RELEASE, "/".join(segments[:2])
    if parts.hostname == ARGOS_NET:
        return ARGOS, ""
    return "", ""


def binds(model: Model, url: str) -> bool:
    """
    Args:
        model: a declared model.
        url: the upstream url of an artefact of the same role.

    Returns:
        Whether the artefact is one of the model's files: same kind, and the
        same repository unless the kind is Argos.
    """
    kind, repo = artefact_source(url)
    return model.kind == kind and (kind == ARGOS or model.repo == repo)


def binding(
    role_models: Iterable[Model], urls: Mapping[str, str]
) -> dict[str, list[str]]:
    """
    Args:
        role_models: the models of one role.
        urls: artefact name to upstream url, of the same role.

    Returns:
        Artefact name to the keys of every model it binds to.
    """
    listed = list(role_models)
    return {
        name: [model.key for model in listed if binds(model, url)]
        for name, url in urls.items()
    }


def binding_problems(
    role: str, role_models: Iterable[Model], urls: Mapping[str, str]
) -> list[str]:
    """
    Args:
        role: the role name, for the message.
        role_models: the models of the role.
        urls: artefact name to upstream url, of the same role.

    Returns:
        One line per artefact that binds to no model or to several, and per
        file model no artefact binds to.
    """
    listed = list(role_models)
    bound = binding(listed, urls)
    found = [
        f"{role}/{name}: binds to {len(keys)} models"
        + (f" ({', '.join(keys)})" if keys else "")
        + ", not exactly one"
        for name, keys in bound.items()
        if len(keys) != 1
    ]
    used = {key for keys in bound.values() for key in keys}
    found.extend(
        f"{role}/{model.key}: a {model.kind} model no artefact binds to"
        for model in listed
        if model.kind in FILE_KINDS and model.key not in used
    )
    return found


def registry_key(model: Model) -> str:
    """
    Args:
        model: a declared model.

    Returns:
        The key the upstream source lists the model under: the LiteLLM
        registry id of a remote model, the repository of a Hugging Face or
        GitHub release model, the tag of an Ollama model, ``argos`` for the
        Argos index.
    """
    if model.kind == REMOTE:
        head, _, rest = model.model.partition("/")
        if rest.startswith(f"{model.provider}/"):
            return rest
        return rest if head == model.provider else model.model
    if model.kind == OLLAMA:
        return model.tag
    if model.kind == ARGOS:
        return ARGOS
    return model.repo
