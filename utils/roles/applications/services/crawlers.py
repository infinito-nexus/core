"""Single-source-of-truth resolver for the crawler protection of an application.

Reads ``services.<entity>.crawlers`` of the application, the shared values of
``sys-front-crawlers`` and the check page of ``svc-prx-openresty``. The result
is what the vhost templates render from and what the proxy's Lua code reads as
JSON, so both sides see the same rules.

An application without the block is not protected. A block that is there has to
be complete: a missing or misspelled key raises instead of leaving a gap.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from utils.roles.applications.config import get
from utils.roles.entity.name import entity_name

SHARED_APPLICATION_ID = "sys-front-crawlers"
PROXY_APPLICATION_ID = "svc-prx-openresty"
LIMITED_WAYS = ("sign_in", "machines", "pages")
OPEN_WAYS = ("open", "sign_in", "machines", "queries")
CREDENTIALS = ("cookie", "authorization")
_TRUE = ("true", "1", "yes", "on")
_FALSE = ("false", "0", "no", "off")


def crawlers_path(application_id: str) -> str:
    """
    Args:
        application_id: the application to protect.

    Returns:
        The config path of its ``crawlers`` block.
    """
    return f"services.{entity_name(application_id)}.crawlers"


def _flag(value: Any, where: str) -> bool:
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(f"{where} is {value!r}, expected true or false")


def _part(raw: Any, where: str, required: tuple[str, ...]) -> dict[str, Any]:
    """
    Args:
        raw: the declared mapping.
        where: its config path, for the message.
        required: the keys it has to carry, and the only ones it may carry.

    Returns:
        ``raw`` as a dict.

    Raises:
        TypeError: it is no mapping.
        ValueError: a key is missing or a key is unknown.
    """
    if not isinstance(raw, Mapping):
        raise TypeError(f"{where} must be a mapping with {', '.join(required)}")
    missing = [key for key in required if key not in raw]
    unknown = [key for key in raw if key not in required]
    if missing or unknown:
        raise ValueError(
            f"{where}: missing keys {missing}, unknown keys {unknown}; "
            f"expected exactly {', '.join(required)}"
        )
    return dict(raw)


def _bucket(raw: Any, where: str, share: float) -> dict[str, Any]:
    """
    Args:
        raw: the declared ``rate`` and ``burst``.
        where: its config path, for the message.
        share: the part of both that one network address may use up.

    Returns:
        The limit of all visitors together, and below ``each`` the one of a
        single address.
    """
    part = _part(raw, where, ("rate", "burst"))
    rate, burst = float(part["rate"]), int(part["burst"])
    if rate <= 0 or burst < 0:
        raise ValueError(f"{where}: rate must be above 0 and burst not below 0")
    return {
        "rate": rate,
        "burst": burst,
        "each": {"rate": rate * share, "burst": burst * share},
    }


def _address(value: Any, where: str) -> str:
    text = str(value)
    if not re.fullmatch(r"/[^\s?#]*", text):
        raise ValueError(f"{where} is {value!r}, expected a path without a query")
    return text


def _patterns(raw: Any, where: str) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        raise TypeError(f"{where} must be a list")
    for pattern in raw:
        if not str(pattern).startswith("^/"):
            raise ValueError(f"{where}: {pattern!r} must start with '^/'")
        try:
            re.compile(str(pattern))
        except re.error as exc:
            raise ValueError(f"{where}: {pattern!r} is no pattern: {exc}") from exc
    return [str(pattern) for pattern in raw]


def _names(raw: Any, where: str) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        raise TypeError(f"{where} must be a list")
    return [str(name) for name in raw]


def _question(raw: Any, where: str) -> dict[str, Any]:
    part = _part(raw, where, ("path", "signed_in"))
    statuses = [int(status) for status in _names(part["signed_in"], where)]
    if not statuses or min(statuses) < 200 or max(statuses) > 499:
        raise ValueError(f"{where}.signed_in needs statuses from 200 to 499")
    return {
        "path": _address(part["path"], f"{where}.path"),
        "signed_in": statuses,
    }


def _challenge(raw: Any, where: str) -> dict[str, Any]:
    part = _part(raw, where, ("realm", "paths"))
    realm = str(part["realm"])
    if not re.fullmatch(r'[^"\\\x00-\x1f]+', realm):
        raise ValueError(f"{where}.realm is {realm!r}, expected plain text")
    return {"realm": realm, "paths": _patterns(part["paths"], f"{where}.paths")}


def _queries(raw: Any, where: str) -> list[dict[str, str]]:
    if not isinstance(raw, (list, tuple)):
        raise TypeError(f"{where} must be a list")
    parts = [_part(entry, where, ("query", "path")) for entry in raw]
    paths = _patterns([part["path"] for part in parts], where)
    return [
        {"query": str(part["query"]), "path": path}
        for part, path in zip(parts, paths, strict=True)
    ]


def _session(raw: Any, where: str) -> dict[str, Any]:
    part = _part(
        raw, where, ("cookies", "remember", "sign_in", "questions", "challenge")
    )
    cookies = _names(part["cookies"], f"{where}.cookies")
    if not cookies:
        raise ValueError(f"{where}.cookies names no cookie of a signed-in person")
    sign_in = _part(part["sign_in"], f"{where}.sign_in", ("path", "argument"))
    questions = _part(part["questions"], f"{where}.questions", CREDENTIALS)
    return {
        "cookies": cookies,
        "remember": _names(part["remember"], f"{where}.remember"),
        "sign_in": {
            "path": _address(sign_in["path"], f"{where}.sign_in.path"),
            "argument": str(sign_in["argument"]),
        },
        "questions": {
            kind: _question(questions[kind], f"{where}.questions.{kind}")
            for kind in CREDENTIALS
        },
        "challenge": _challenge(part["challenge"], f"{where}.challenge"),
    }


def _ways(raw: Any, where: str, sign_in_path: str) -> dict[str, list[str]]:
    part = _part(raw, where, OPEN_WAYS)
    ways = {way: _patterns(part[way], f"{where}.{way}") for way in OPEN_WAYS[:3]} | {
        "queries": _queries(part["queries"], f"{where}.queries")
    }
    if not any(re.search(pattern, sign_in_path) for pattern in ways["sign_in"]):
        raise ValueError(
            f"{where}.sign_in does not match {sign_in_path!r}: without it nobody "
            "gets past the check page and the full limit"
        )
    return ways


def is_check_enabled(block: Any) -> bool:
    """
    Args:
        block: the rendered ``crawlers`` block of an application, or empty.

    Returns:
        Whether the application puts the check page before its pages.
    """
    if not isinstance(block, Mapping) or not isinstance(block.get("check"), Mapping):
        return False
    return _flag(block["check"].get("enabled", False), "crawlers.check.enabled")


def get_crawlers_config(
    applications: Mapping[str, Any], application_id: str
) -> dict[str, Any]:
    """Resolve the crawler protection of one application.

    Args:
        applications: the merged applications with the ``crawlers`` block of
            ``application_id`` already rendered.
        application_id: the application to protect.

    Returns:
        ``{"app", "active": False}`` when the application declares no block or
        switches both parts off, else a dict with::

            app        str  - the application id, the prefix of every counter
            active     bool - True
            addresses  dict - internal locations ``visitor`` and ``busy``
            memory     dict - ``size`` of the shared memory and the seconds
                              ``signed``, ``known``, ``visitor``, ``asking``
            questions  dict - ``timeout`` and one limit per kind of credential
                              for the questions about unknown ones
            session    dict - ``cookies``, ``remember``, ``sign_in``,
                              ``questions``, ``challenge``
            ways       dict - patterns per class of address
            limit      dict - ``enabled`` and one limit per class, the one of
                              the check page below ``check``
            check      dict - ``enabled`` and how to reach the check page

        A limit is ``{rate, burst, each}``, ``each`` being the ``{rate,
        burst}`` of a single network address.

    Raises:
        TypeError: a part of the block has the wrong shape.
        ValueError: the block is incomplete or contradicts itself.
    """

    def read(app: str, path: str) -> Any:
        return get(
            applications=applications, application_id=app, config_path=path, strict=True
        )

    where = f"{application_id}: {crawlers_path(application_id)}"
    raw = get(
        applications=applications,
        application_id=application_id,
        config_path=crawlers_path(application_id),
        strict=False,
        default={},
        skip_missing_app=True,
    )
    if not raw:
        return {"app": application_id, "active": False}

    block = _part(raw, where, ("limit", "check", "session", "ways"))
    limit = _part(block["limit"], f"{where}.limit", ("enabled", *LIMITED_WAYS))
    check = _part(block["check"], f"{where}.check", ("enabled",))
    limited = _flag(limit["enabled"], f"{where}.limit.enabled")
    checked = _flag(check["enabled"], f"{where}.check.enabled")
    session = _session(block["session"], f"{where}.session")
    shared = {
        name: read(SHARED_APPLICATION_ID, f"services.crawlers.{name}")
        for name in ("addresses", "memory", "questions", "share_percent")
    }
    page = dict(read(PROXY_APPLICATION_ID, "services.anubis.check"))
    share = float(shared["share_percent"]) / 100
    resolved = {
        "app": application_id,
        "active": limited or checked,
        "addresses": dict(shared["addresses"]),
        "memory": dict(shared["memory"]),
        "questions": {
            "timeout": shared["questions"]["timeout"],
            **{
                kind: _bucket(shared["questions"][kind], f"questions.{kind}", share)
                for kind in CREDENTIALS
            },
        },
        "session": session,
        "ways": _ways(block["ways"], f"{where}.ways", session["sign_in"]["path"]),
        "limit": {
            "enabled": limited,
            "check": _bucket(page.pop("limit"), "anubis.check.limit", share),
            **{
                way: _bucket(limit[way], f"{where}.limit.{way}", share)
                for way in LIMITED_WAYS
            },
        },
        "check": {"enabled": checked, **page},
    }
    if not resolved["active"]:
        return {"app": application_id, "active": False}
    return resolved
