from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from utils.cache.yaml import load_yaml
from utils.legal.facts import ai_is_off, ai_services, direct_url, is_on
from utils.legal.providers import (
    by_hand,
    choosing,
    named_by_hand,
    provider_key,
    recipients_by_hand,
    with_recipients,
)
from utils.legal.schema import RECIPIENT_KEYS, TRANSFER_KEYS, upstream_problems
from utils.legal.vocabulary import LEGAL_ROLE, load_vocabulary
from utils.roles.applications.services.registry import (
    build_service_registry_from_applications,
)

GATEWAY_ROLE = "svc-ai-litellm"
GATEWAY_SERVICE = "litellm"
UPSTREAMS_FILE = Path("roles") / LEGAL_ROLE / "files" / "ai_providers.yml"
WAY_OUT = f"add it there or list the recipients in {provider_key(GATEWAY_ROLE)}"
OWN_SERVER = "set `traits.local: true` on the model for a server of your own, else"

Found = tuple[list[dict[str, Any]], list[str]]


@dataclass(frozen=True)
class Sources:
    """
    Args:
        instance: the merged ``service_provider`` mapping.
        gateway: ``remote``, whether the host uses the model gateway of another
            host, ``models``, the declared remote models whose provider holds
            a key, and ``chat_model``, the alias a role with ``ai.pinned`` asks
            for, which may be one of a local model.
        upstreams: the mapping :func:`load_upstreams` returns.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.
    """

    instance: dict[str, Any]
    gateway: dict[str, Any]
    upstreams: dict[str, dict[str, Any]]
    vocabulary: dict[str, Any]


@dataclass(frozen=True)
class Ways:
    """
    Args:
        roles: role that leaves its recipients to the instance mapped to the
            roles its AI services lead to while they are on.
        direct: such a role mapped to the address it sends its AI requests to
            while all of them are off.
        pinned: such roles that ask the gateway for its chat model alone.
    """

    roles: dict[str, list[str]]
    direct: dict[str, str]
    pinned: frozenset[str]


def load_upstreams(root: Path, vocabulary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """
    Args:
        root: repository root holding ``roles/web-svc-legal``.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        Provider key of the model gateway mapped to its recipient, or to the
        ``role`` whose recipients the inventory lists by hand.

    Raises:
        ValueError: an entry breaks the schema, naming its key.
    """
    upstreams = load_yaml(root / UPSTREAMS_FILE)
    problems = [
        problem
        for provider, entry in upstreams.items()
        for problem in upstream_problems(
            f"{UPSTREAMS_FILE}: {provider}", entry, vocabulary
        )
    ]
    if problems:
        raise ValueError("; ".join(problems))
    return upstreams


def load_sources(
    root: Path, instance: dict[str, Any], gateway: dict[str, Any]
) -> Sources:
    """
    Args:
        root: repository root holding ``roles/web-svc-legal``.
        instance: as in :class:`Sources`.
        gateway: as in :class:`Sources`.

    Returns:
        The sources with the upstreams and the vocabulary of ``root``.

    Raises:
        ValueError: as for :func:`load_upstreams`.
    """
    vocabulary = load_vocabulary(root)
    return Sources(instance, gateway, load_upstreams(root, vocabulary), vocabulary)


def _joined(found: list[Found]) -> Found:
    every = [recipient for recipients, _ in found for recipient in recipients]
    return (
        [recipient for i, recipient in enumerate(every) if recipient not in every[:i]],
        [key for _, missing in found for key in missing],
    )


def _entry(provider: str, upstreams: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if provider not in upstreams:
        raise ValueError(
            f"the AI provider `{provider}` has no entry in {UPSTREAMS_FILE}; {WAY_OUT}"
        )
    return upstreams[provider]


def _is_local(model: dict[str, Any], upstreams: dict[str, dict[str, Any]]) -> bool:
    if "api_base" not in model or (model.get("traits") or {}).get("local") is not True:
        return False
    entry = _entry(model["provider"], upstreams)
    host = urlsplit(str(model["api_base"])).hostname
    return "role" not in entry and host != entry["host"]


def _upstream(
    model: dict[str, Any], upstreams: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    provider = model["provider"]
    entry = _entry(provider, upstreams)
    if "role" in entry or "api_base" not in model:
        return entry
    host = urlsplit(str(model["api_base"])).hostname
    if host != entry["host"]:
        raise ValueError(
            f"the model `{model['alias']}` of the AI provider `{provider}` goes to "
            f"`{host}`, which has no entry in {UPSTREAMS_FILE}; {OWN_SERVER} {WAY_OUT}"
        )
    return entry


def _always_forwards(app: str, sources: Sources) -> bool:
    return any(entry.get("role") == app for entry in sources.upstreams.values())


def _listed(app: str, sources: Sources) -> Found:
    answers = (
        named_by_hand(sources.instance)
        if _always_forwards(app, sources)
        else by_hand(sources.instance)
    )
    if app not in answers:
        return [], [provider_key(app)]
    return recipients_by_hand(app, sources.instance, sources.vocabulary), []


def _recipient(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: entry[k] for k in (*RECIPIENT_KEYS, *TRANSFER_KEYS) if k in entry}


def _behind_model(model: dict[str, Any], sources: Sources) -> Found:
    entry = _upstream(model, sources.upstreams)
    if "role" in entry:
        return _listed(entry["role"], sources)
    return [_recipient(entry)], []


def _behind_url(app: str, url: str, sources: Sources) -> Found:
    host = urlsplit(url).hostname
    for entry in sources.upstreams.values():
        if "role" not in entry and entry["host"] == host:
            return [_recipient(entry)], []
    if app in by_hand(sources.instance):
        return _listed(app, sources)
    raise ValueError(
        f"`{app}` sends its AI requests to `{host}`, which has no entry in "
        f"{UPSTREAMS_FILE}; add it there or list the recipients in "
        f"{provider_key(app)}, `[]` for a server of your own"
    )


def _behind_gateway(sources: Sources) -> Found:
    if GATEWAY_ROLE in named_by_hand(sources.instance) or sources.gateway["remote"]:
        return _listed(GATEWAY_ROLE, sources)
    return _joined(
        [
            _behind_model(model, sources)
            for model in sources.gateway["models"]
            if not _is_local(model, sources.upstreams)
        ]
    )


def _ways(
    facts: dict[str, Any], services: dict[str, Any], registry: dict[str, Any]
) -> list[str]:
    providers = {
        GATEWAY_SERVICE: GATEWAY_ROLE,
        **{key: registry[key]["role"] for key in ai_services(facts) if key in registry},
    }
    return [
        role
        for key, role in providers.items()
        if is_on((services.get(key) or {}).get("enabled"))
    ]


def _asked(sources: Sources) -> Sources:
    models = [
        model
        for model in sources.gateway["models"]
        if model["alias"] == sources.gateway["chat_model"]
    ]
    return replace(sources, gateway={**sources.gateway, "models": models})


def _behind_role(app: str, ways: Ways, quiet: set[str], sources: Sources) -> Found:
    if app == GATEWAY_ROLE:
        return _behind_gateway(sources)
    if app in quiet:
        return [], []
    if app in named_by_hand(sources.instance):
        return _listed(app, sources)
    if app in ways.direct:
        return _behind_url(app, ways.direct[app], sources)
    if not ways.roles.get(app):
        return _listed(app, sources)
    return _joined(
        [
            _behind_gateway(_asked(sources))
            if role == GATEWAY_ROLE and app in ways.pinned
            else _behind_role(role, ways, quiet, sources)
            for role in ways.roles[app]
        ]
    )


def _all_ways(roles: dict[str, dict[str, Any]], applications: dict[str, Any]) -> Ways:
    registry = build_service_registry_from_applications(applications)
    chosen = choosing(roles)
    direct = {app: direct_url(applications[app]) for app in chosen}
    return Ways(
        roles={
            app: _ways(roles[app]["ai"], applications[app]["services"], registry)
            for app in chosen
        },
        direct={app: url for app, url in direct.items() if url is not None},
        pinned=frozenset(app for app in chosen if roles[app]["ai"].get("pinned")),
    )


def named(
    roles: dict[str, dict[str, Any]], applications: dict[str, Any], sources: Sources
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """
    Args:
        roles: deployed role mapped to its ``legal`` declaration.
        applications: the merged ``applications`` tree.
        sources: where the recipients come from.

    Returns:
        ``roles`` with every ``recipients: instance`` replaced, and the sorted
        inventory keys that are still missing. A list the inventory keeps by
        hand for the role wins while it names somebody. Otherwise the role
        names whom its AI services lead to while they are on: the active
        providers of the gateway for ``litellm``, only the one behind its chat
        model for a role with ``ai.pinned``, and for another role's service in
        ``ai.service`` the recipients of that role. With all of
        them off it names the provider ``ai.direct`` leads to while that way
        is on, or nobody for an address no provider answers at while its list
        by hand is empty. Else it needs a list by hand, which may be empty, and
        so does a role behind such a service that ``roles`` does not hold. The
        list of a ``role`` in ``sources.upstreams`` has to name somebody, since
        such a role always sends the requests on.

    Raises:
        ValueError: an active provider or the host of a direct way has no
            recipient, naming it, or a recipient listed by hand breaks the
            schema.
    """
    ways = _all_ways(roles, applications)
    quiet = roles.keys() - ways.roles.keys()
    found = {app: _behind_role(app, ways, quiet, sources) for app in ways.roles}
    replaced = {
        app: with_recipients(roles[app], recipients)
        for app, (recipients, _) in found.items()
    }
    return {**roles, **replaced}, sorted(set(_joined(list(found.values()))[1]))


def reached(
    roles: dict[str, dict[str, Any]],
    applications: dict[str, Any],
    sources: Sources,
    shared: dict[str, list[str]],
) -> dict[str, dict[str, dict[str, Any]]]:
    """
    Args:
        roles: deployed role mapped to its ``legal`` declaration, with every
            ``recipients: instance`` still in place.
        applications: the merged ``applications`` tree.
        sources: where the recipients come from.
        shared: role mapped to the deployed providers it uses, as in
            ``utils.legal.facts.collect``.

    Returns:
        Each role with ``ai.pinned`` that uses the gateway mapped to the
        declaration of the gateway as it reads at the site of that role: it
        names whom the role and the other AI roles it uses there name, in
        place of every active provider.

    Raises:
        ValueError: as for :func:`named`.
    """
    ways = _all_ways(roles, applications)
    quiet = roles.keys() - ways.roles.keys()
    narrowed = {}
    for app in sorted(ways.pinned & shared.keys()):
        if GATEWAY_ROLE not in shared[app]:
            continue
        asking = [
            role
            for role in [app, *shared[app]]
            if role != GATEWAY_ROLE and ways.roles.get(role)
        ]
        found, _ = _joined(
            [_behind_role(role, ways, quiet, sources) for role in asking]
        )
        narrowed[app] = {GATEWAY_ROLE: with_recipients(roles[GATEWAY_ROLE], found)}
    return narrowed


def _known(
    app: str, ways: Ways, quiet: set[str], sources: Sources
) -> tuple[list[dict[str, Any]], bool]:
    known: list[dict[str, Any]] = []
    complete = True
    for alone in [[model] for model in sources.gateway["models"]] or [[]]:
        one = replace(sources, gateway={**sources.gateway, "models": alone})
        try:
            found, missing = _behind_role(app, ways, quiet, one)
        except ValueError:
            complete = False
            continue
        known += found
        complete = complete and not missing
    return known, complete


def _without(app: str, sources: Sources) -> Sources:
    legal = sources.instance["legal"]
    kept = {role: entry for role, entry in legal["providers"].items() if role != app}
    return replace(
        sources, instance={**sources.instance, "legal": {**legal, "providers": kept}}
    )


def lists_in_doubt(
    roles: dict[str, dict[str, Any]], applications: dict[str, Any], sources: Sources
) -> dict[str, list[str]]:
    """
    Args:
        roles: deployed role mapped to its ``legal`` declaration.
        applications: the merged ``applications`` tree.
        sources: where the recipients come from.

    Returns:
        The sorted inventory keys of the lists by hand that may be out of
        date: ``beside`` for a list next to providers the role names without
        it, ``alone`` for a list that alone keeps the AI of a role on the
        pages while every AI service of the role is off. A list the deploy
        needs, because a provider behind it is unknown, is in ``beside`` only
        while it leaves out a provider that is known.

    Raises:
        ValueError: a recipient listed by hand breaks the schema.
    """
    ways = _all_ways(roles, applications)
    quiet = roles.keys() - ways.roles.keys()
    led = {role for lead in ways.roles.values() for role in lead}
    beside = []
    for app in sorted(by_hand(sources.instance).keys() & (ways.roles.keys() | led)):
        known, complete = _known(app, ways, quiet, _without(app, sources))
        listed = recipients_by_hand(app, sources.instance, sources.vocabulary)
        left_out = {entry["name"] for entry in known} - {e["name"] for e in listed}
        if left_out or (known and complete):
            beside.append(provider_key(app))
    alone = [
        provider_key(app)
        for app in sorted(named_by_hand(sources.instance) & ways.roles.keys())
        if ai_is_off(applications[app])
    ]
    return {"beside": beside, "alone": alone}


def resolved(
    roles: dict[str, dict[str, Any]], applications: dict[str, Any], sources: Sources
) -> dict[str, dict[str, Any]]:
    """
    Args:
        roles: deployed role mapped to its ``legal`` declaration.
        applications: the merged ``applications`` tree.
        sources: where the recipients come from.

    Returns:
        ``roles`` with every ``recipients: instance`` replaced, as for
        :func:`named`.

    Raises:
        KeyError: an inventory key is still missing, naming every one.
        ValueError: as for :func:`named`.
    """
    derived, missing = named(roles, applications, sources)
    if missing:
        raise KeyError(f"{', '.join(missing)} not set")
    return derived
