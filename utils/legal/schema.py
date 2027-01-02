from __future__ import annotations

import re
from typing import Any

from utils.legal.facts import ai_services
from utils.legal.native import ENTRY_TOPICS
from utils.legal.pages.build import PAGES

TOP_KEYS = (
    "processing",
    "storage",
    "external_hosts",
    "ai",
    "publishes_user_content",
    "native_entry",
)
REQUIRED_TOP_KEYS = TOP_KEYS[:-1]
PROCESSING_KEYS = ("purpose", "data", "basis", "retention", "recipients", "evidence")
RECIPIENT_KEYS = ("name", "country")
TRANSFER_KEYS = ("safeguard", "onward")
ONWARD_KEYS = ("country", "safeguard")
PROCESSOR_KEYS = ("name", "purpose", "country")
STORAGE_KEYS = (
    "name",
    "kind",
    "purpose",
    "category",
    "lifetime",
    "party",
    "evidence",
)
OUTLIVING_KINDS = frozenset({"local_storage", "indexed_db", "cache"})
HOST_KEYS = ("host", "purpose", "country", "evidence")
UPSTREAM_KEYS = ("name", "country", "host", "evidence")
AI_KEYS = ("interaction", "synthetic", "models")
INSTANCE_DECLARED = "instance"
ROUTES_WITH_REASON = frozenset({"script", "none"})
_COUNTRY = re.compile(r"^[A-Z]{2}$")
_HOST = re.compile(r"^(?=.{1,253}$)(?:\*\.)?(?:[a-z0-9-]+\.)+[a-z]{2,}$")
_PATH = re.compile(r"^/[A-Za-z0-9._~%/-]*$")
_SERVICE_PATH = re.compile(r"^[a-z0-9_-]+(?:\.[a-z0-9_-]+)+$")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _keys(
    where: str, entry: Any, required: tuple[str, ...], optional: tuple[str, ...]
) -> list[str]:
    if not isinstance(entry, dict):
        return [f"{where}: must be a mapping"]
    problems = [
        f"{where}: unknown key `{key}`"
        for key in sorted(set(entry) - set(required) - set(optional), key=str)
    ]
    problems += [f"{where}: missing `{key}`" for key in required if key not in entry]
    return problems


def _term(where: str, value: Any, terms: frozenset[str], vocabulary: str) -> list[str]:
    if isinstance(value, str) and value in terms:
        return []
    return [f"{where}: `{value}` is not a key of the `{vocabulary}` vocabulary"]


def _evidence(where: str, entry: dict) -> list[str]:
    if "evidence" in entry and not _text(entry["evidence"]):
        return [f"{where}.evidence: must name the upstream document or the setting"]
    return []


def _country(where: str, entry: dict, vocabulary: dict[str, Any]) -> list[str]:
    country = entry.get("country")
    if country is None:
        return []
    if not isinstance(country, str) or not _COUNTRY.match(country):
        return [f"{where}.country: `{country}` is no ISO 3166-1 alpha-2 code"]
    if country in vocabulary["eea"]:
        if "safeguard" in entry:
            return [
                f"{where}.safeguard: only a country outside the EU and EEA takes one"
            ]
        return []
    if "safeguard" not in entry:
        return [f"{where}: missing `safeguard` for the transfer to {country}"]
    return _term(
        f"{where}.safeguard", entry["safeguard"], vocabulary["safeguards"], "safeguards"
    )


def _transfer(where: str, entry: dict, vocabulary: dict[str, Any]) -> list[str]:
    problems = _country(where, entry, vocabulary)
    if "onward" not in entry:
        return problems
    here, onward = f"{where}.onward", entry["onward"]
    wrong = _keys(here, onward, ONWARD_KEYS, ())
    if not wrong and onward["country"] in vocabulary["eea"]:
        wrong.append(f"{here}.country: must lie outside the EU and EEA")
    return problems + (wrong or _country(here, onward, vocabulary))


def _list(where: str, value: Any) -> list[str] | None:
    if isinstance(value, list):
        return None
    return [f"{where}: must be a list, `[]` when there is nothing to declare"]


def recipients_problems(
    where: str, value: Any, vocabulary: dict[str, Any]
) -> list[str]:
    """
    Args:
        where: the key path the messages name.
        value: a list of ``{name, country, safeguard, onward}`` recipients.
            ``onward`` is ``{country, safeguard}``, the country outside the EU
            and EEA the recipient can send the data on to.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        One message per problem; empty when every recipient is valid.
    """
    wrong = _list(where, value)
    if wrong is not None:
        return wrong
    problems: list[str] = []
    for index, recipient in enumerate(value):
        here = f"{where}[{index}]"
        found = _keys(here, recipient, RECIPIENT_KEYS, TRANSFER_KEYS)
        if not found and not _text(recipient["name"]):
            found.append(f"{here}.name: must be a non-empty string")
        problems += found or _transfer(here, recipient, vocabulary)
    return problems


def upstream_problems(where: str, entry: Any, vocabulary: dict[str, Any]) -> list[str]:
    """
    Args:
        where: the key path the messages name.
        entry: one provider of ``files/ai_providers.yml``: ``{role}``, or
            ``{name, country, safeguard, onward, host, evidence}``.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        One message per problem; empty when the entry is valid.
    """
    if isinstance(entry, dict) and "role" in entry:
        problems = _keys(where, entry, ("role",), ())
        if not problems and not _text(entry["role"]):
            problems.append(f"{where}.role: must be a non-empty string")
        return problems
    problems = _keys(where, entry, UPSTREAM_KEYS, TRANSFER_KEYS)
    if problems:
        return problems
    if not _text(entry["name"]):
        problems.append(f"{where}.name: must be a non-empty string")
    if not isinstance(entry["host"], str) or not _HOST.match(entry["host"]):
        problems.append(f"{where}.host: `{entry['host']}` is no host name")
    problems += _transfer(where, entry, vocabulary)
    return problems + _evidence(where, entry)


def processors_problems(
    where: str, value: Any, vocabulary: dict[str, Any]
) -> list[str]:
    """
    Args:
        where: the key path the messages name.
        value: a list of ``{name, purpose, country, safeguard}`` processors.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.

    Returns:
        One message per problem; empty when every processor is valid.
    """
    wrong = _list(where, value)
    if wrong is not None:
        return wrong
    problems: list[str] = []
    for index, processor in enumerate(value):
        here = f"{where}[{index}]"
        found = _keys(here, processor, PROCESSOR_KEYS, ("safeguard",))
        if not found:
            if not _text(processor["name"]):
                found.append(f"{here}.name: must be a non-empty string")
            found += _term(
                f"{here}.purpose",
                processor["purpose"],
                vocabulary["purposes"],
                "purposes",
            )
            found += _country(here, processor, vocabulary)
        problems += found
    return problems


def _retention(where: str, value: Any, vocabulary: dict[str, Any]) -> list[str]:
    if not isinstance(value, dict):
        return _term(where, value, vocabulary["retention"], "retention")
    path = value.get("days")
    if set(value) == {"days"} and isinstance(path, str) and _SERVICE_PATH.match(path):
        return []
    return [
        (
            f"{where}: a mapping holds `days` alone, the setting with the number of "
            "days as a dotted path below the services of the role"
        )
    ]


def _processing(entry: Any, where: str, vocabulary: dict[str, Any]) -> list[str]:
    problems = _keys(where, entry, PROCESSING_KEYS, ())
    if problems:
        return problems
    problems += _term(
        f"{where}.purpose", entry["purpose"], vocabulary["purposes"], "purposes"
    )
    data = entry["data"]
    if not isinstance(data, list) or not data:
        problems.append(f"{where}.data: must be a non-empty list")
    else:
        for item in data:
            problems += _term(f"{where}.data", item, vocabulary["data"], "data")
    problems += _term(f"{where}.basis", entry["basis"], vocabulary["bases"], "bases")
    problems += _retention(f"{where}.retention", entry["retention"], vocabulary)
    if entry["recipients"] != INSTANCE_DECLARED:
        problems += recipients_problems(
            f"{where}.recipients", entry["recipients"], vocabulary
        )
    return problems + _evidence(where, entry)


def _cleared(where: str, entry: dict) -> list[str]:
    needed = entry["kind"] in OUTLIVING_KINDS and entry["lifetime"] == "session"
    if needed == ("cleared" in entry) and (not needed or _text(entry["cleared"])):
        return []
    return [
        (
            f"{where}.cleared: names where the application deletes the entry at "
            "sign-out, only while `lifetime` is `session` for a `kind` that "
            "outlives the browser"
        )
    ]


def _storage(entry: Any, where: str, vocabulary: dict[str, Any]) -> list[str]:
    problems = _keys(where, entry, STORAGE_KEYS, ("cleared",))
    if problems:
        return problems
    if not _text(entry["name"]):
        problems.append(f"{where}.name: must be the name or a `*` pattern")
    checks = (
        ("kind", "storage_kinds"),
        ("purpose", "purposes"),
        ("lifetime", "retention"),
        ("party", "parties"),
    )
    for field, terms in checks:
        problems += _term(f"{where}.{field}", entry[field], vocabulary[terms], terms)
    if entry["category"] not in vocabulary["cookie_categories"]:
        problems.append(
            f"{where}.category: `{entry['category']}` is not a key of the "
            "`cookie_categories` vocabulary"
        )
    return problems + _evidence(where, entry) + _cleared(where, entry)


def _host(entry: Any, where: str, vocabulary: dict[str, Any]) -> list[str]:
    problems = _keys(where, entry, HOST_KEYS, ("safeguard",))
    if problems:
        return problems
    if not isinstance(entry["host"], str) or not _HOST.match(entry["host"]):
        problems.append(f"{where}.host: `{entry['host']}` is no host name")
    problems += _term(
        f"{where}.purpose", entry["purpose"], vocabulary["purposes"], "purposes"
    )
    problems += _country(where, entry, vocabulary)
    return problems + _evidence(where, entry)


def _ai_service(facts: dict[str, Any], uses_ai: bool) -> list[str]:
    services = ai_services(facts)
    if "service" not in facts or (uses_ai and services and all(map(_text, services))):
        return []
    return [
        (
            "ai.service: names the services of the role its AI runs through, only "
            "while `interaction` or `synthetic` holds"
        )
    ]


def _ai_direct(facts: dict[str, Any]) -> list[str]:
    if "direct" not in facts or (
        "service" in facts
        and isinstance(facts["direct"], str)
        and _SERVICE_PATH.match(facts["direct"])
    ):
        return []
    return [
        (
            "ai.direct: names, as a dotted path below the services of the role, the "
            "way its AI takes to a provider without them, only beside `service`"
        )
    ]


def _ai_pinned(facts: dict[str, Any]) -> list[str]:
    if "pinned" not in facts or ("service" in facts and facts["pinned"] is True):
        return []
    return ["ai.pinned: only `true`, and only beside `service`"]


def _ai(value: Any, vocabulary: dict[str, Any]) -> list[str]:
    problems = _keys("ai", value, AI_KEYS, ("service", "direct", "pinned"))
    if problems:
        return problems
    for flag in ("interaction", "synthetic"):
        if not isinstance(value[flag], bool):
            problems.append(f"ai.{flag}: must be true or false")
    problems += _term(
        "ai.models", value["models"], vocabulary["ai_models"], "ai_models"
    )
    if problems:
        return problems
    uses_ai = value["interaction"] or value["synthetic"]
    if uses_ai == (value["models"] == "none"):
        problems.append(
            "ai.models: `none` exactly when neither `interaction` nor `synthetic` holds"
        )
    problems += _ai_service(value, uses_ai)
    return problems + _ai_direct(value) + _ai_pinned(value)


def _url_path(where: str, value: Any) -> list[str]:
    if isinstance(value, str) and _PATH.match(value):
        return []
    return [f"{where}: `{value}` is no absolute URL path"]


def _paths(value: Any) -> list[str]:
    if not isinstance(value, dict) or not value:
        return [
            "native_entry.paths: must map a legal page to the application's address"
        ]
    problems = [
        f"native_entry.paths: `{page}` is none of {list(PAGES)}"
        for page in value
        if page not in PAGES
    ]
    for page, path in value.items():
        problems += _url_path(f"native_entry.paths.{page}", path)
    if len(set(map(str, value.values()))) != len(value):
        problems.append("native_entry.paths: every address may lead to one page only")
    if not set(value) & set(ENTRY_TOPICS):
        problems.append(
            f"native_entry.paths: must map at least one of {list(ENTRY_TOPICS)}"
        )
    return problems


def _page(native_entry: dict[str, Any]) -> list[str]:
    if "page" not in native_entry:
        return []
    return _url_path("native_entry.page", native_entry["page"])


def _native_entry(value: Any, vocabulary: dict[str, Any]) -> list[str]:
    problems = _keys(
        "native_entry",
        value,
        ("route",),
        ("reason", "selector", "paths", "page", "per_network"),
    )
    if problems:
        return problems
    route = value["route"]
    problems = _term("native_entry.route", route, vocabulary["routes"], "routes")
    if problems:
        return problems
    if route in ROUTES_WITH_REASON and not _text(value.get("reason")):
        problems.append(
            f"native_entry.reason: route `{route}` must say why the earlier routes "
            "do not fit"
        )
    if (route == "selector") != ("selector" in value):
        problems.append(
            "native_entry.selector: required by and only by route `selector`"
        )
    elif route == "selector" and not _text(value["selector"]):
        problems.append("native_entry.selector: must be a CSS selector")
    if (route == "redirect") != ("paths" in value):
        problems.append("native_entry.paths: required by and only by route `redirect`")
    elif route == "redirect":
        problems += _paths(value["paths"])
    if "per_network" in value and (
        not isinstance(value["per_network"], bool)
        or (route, value["per_network"]) not in (("setting", True), ("selector", False))
    ):
        problems.append(
            "native_entry.per_network: only `true` with route `setting` or `false` "
            "with route `selector`"
        )
    return problems + _page(value)


def validate(declaration: Any, vocabulary: dict[str, Any], web_face: bool) -> list[str]:
    """
    Args:
        declaration: the parsed ``meta/legal.yml`` of one role.
        vocabulary: the mapping ``utils.legal.vocabulary.load_vocabulary`` returns.
        web_face: whether the role serves a site (``meta/server.yml`` or
            ``meta/domains.yml``); only such a role declares ``native_entry``,
            and it must.

    Returns:
        One message per problem; empty when the declaration is valid.
    """
    problems = _keys("legal", declaration, REQUIRED_TOP_KEYS, ("native_entry",))
    if problems:
        return problems
    problems += _sections(declaration, vocabulary)
    problems += _ai(declaration["ai"], vocabulary)
    if not isinstance(declaration["publishes_user_content"], bool):
        problems.append("publishes_user_content: must be true or false")
    return problems + _web_face(declaration, vocabulary, web_face)


def _sections(declaration: dict, vocabulary: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    sections = (
        ("processing", _processing),
        ("storage", _storage),
        ("external_hosts", _host),
    )
    for name, check in sections:
        wrong = _list(name, declaration[name])
        if wrong is not None:
            problems += wrong
            continue
        for index, entry in enumerate(declaration[name]):
            problems += check(entry, f"{name}[{index}]", vocabulary)
    return problems


def _web_face(
    declaration: dict, vocabulary: dict[str, Any], web_face: bool
) -> list[str]:
    if web_face and "native_entry" not in declaration:
        return ["native_entry: a role with a web face must declare its route"]
    if not web_face and "native_entry" in declaration:
        return ["native_entry: only a role with a web face declares a route"]
    if web_face:
        return _native_entry(declaration["native_entry"], vocabulary)
    return []
