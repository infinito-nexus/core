"""What a message about a finding says, who may get it and when none is sent."""

from __future__ import annotations

import datetime as dt
import json
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from utils.roles.applications.wazuh.channels import (
    TO_ALERTMANAGER,
    TO_PERSON,
    alertmanager_channels,
    denied_except,
    mail_channels,
    stays_inside,
)
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.rulebook import APPLICATION, Entry
from utils.roles.applications.wazuh.texts import (
    NEXT,
    OTHER,
    TOLD,
    WHAT,
    WORDS,
    Texts,
    told,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from pathlib import Path

    Rows = Sequence[tuple[str, Entry]]
    Write = Callable[[Rows], list[dict[str, Any]]]

ALERT = "WazuhFinding"
DEPLOY = "deploy"
EXPECTED = "expected"
FINDINGS, EVENTS = "wazuh-findings-v5-*", "wazuh-events-v5-*"
RULE = "wazuh.rule.id"
LARGEST = 65_535
ONLY_IN_A_MAIL = "source"
EXCEPTION = ("rule", "application", "reason", "owner", "until")
RESOLVED = {
    "labels": {"alertname": ALERT},
    "startsAt": "2000-01-01T00:00:00Z",
    "endsAt": "2000-01-01T00:01:00Z",
}
ALWAYS = {
    "since": "{{since.value_as_string}}",
    "source": "{{#source.buckets}}{{key}} {{/source.buckets}}",
}
COUNTED = {
    **ALWAYS,
    "app": "{{key}}",
    "host": "{{#hosts.buckets}}{{key}} {{/hosts.buckets}}",
    "count": "{{total.value_as_string}}",
}
FOUND = {
    **ALWAYS,
    "app": "{{key.0}}",
    "host": "{{key.1}}",
    "rule": "{{key.2}}",
    "count": "{{doc_count}}",
}
NOTED = ("host", "since", "count", "source")
TELLS_APART = ("app", "finding", "rule", "host")
AT_ONCE: dict[str, Any] = {"per_execution": {}}
ONCE_PER_ALERT: dict[str, Any] = {"per_alert": {"actionable_alerts": ["NEW"]}}
SENT = {
    "app": "{{ .CommonLabels.app }}",
    **{name: f"{{{{ .CommonAnnotations.{name} }}}}" for name in (*NOTED, "link")},
}


def subject(values: Mapping[str, str]) -> str:
    return (
        f"[{values['severity']}] {values['app']}: {values[WHAT]} ({values['count']}×)"
    )


def letter(words: Mapping[str, str], values: Mapping[str, str], *, source: bool) -> str:
    """
    Args:
        words: the names of the lines in the language of the receiver.
        values: what each line holds.
        source: whether the receiver may see where it came from.

    Returns:
        The text of a message.
    """
    lines = [
        f"{words[word]}: {values[word]}"
        for word in WORDS
        if source or word != ONLY_IN_A_MAIL
    ]
    return "\n".join([values[WHAT], *lines])


def sent(language: str) -> dict[str, str]:
    """
    Args:
        language: the language of a receiver.

    Returns:
        Where the Alertmanager finds the ``values`` of :func:`letter`.
    """
    return SENT | {
        name: f"{{{{ .CommonAnnotations.{name}_{language} }}}}"
        for name in ("severity", WHAT, NEXT)
    }


def link_of(page: str, entry: Entry, values: Mapping[str, str]) -> str:
    """
    Args:
        page: the address of the dashboard's search with ``{index}`` and
            ``{query}`` in it.
        entry: a rule or a monitor.
        values: where the message finds the application and the rule.

    Returns:
        The address that shows the findings of a rule or the lines a monitor
        counted.
    """
    asked = {APPLICATION: values["app"]}
    if entry.counts:
        asked |= {
            field: value
            for field, value in entry.body["where"].items()
            if isinstance(value, str) and "|" not in field and field != APPLICATION
        }
    else:
        asked[RULE] = values["rule"]
    query = " and ".join(f'{field}:"{value}"' for field, value in asked.items())
    return page.format(
        index=quote(EVENTS if entry.counts else FINDINGS, safe="*"),
        query=quote(query, safe="{}#./"),
    )


def section(key: str, text: str) -> str:
    """
    Args:
        key: a name of :func:`keyed`.
        text: what one row of ``Detection.said`` of the loader gets.

    Returns:
        The part of a template that repeats it for each of them.
    """
    path = f"ctx.results.0.aggregations.said.buckets.{key}.who.buckets"
    return f"{{{{#{path}}}}}{text}{{{{/{path}}}}}"


def values_of(entry: Entry) -> dict[str, str]:
    """
    Args:
        entry: a rule or a monitor.

    Returns:
        Where a template of the indexer finds what differs from alert to alert.
    """
    return COUNTED if entry.counts else FOUND


def alert(
    entry: Entry, about: Mapping[str, Mapping[str, str]], page: str, *, expected: bool
) -> str:
    """
    Args:
        entry: a rule or a monitor.
        about: per language what :meth:`Texts.about` returns.
        page: what :func:`link_of` takes.
        expected: whether a deploy raises it by itself.

    Returns:
        One alert as the Alertmanager reads it. What a monitor counted is one
        alert per application, because its lines may come from several hosts.
    """
    values = values_of(entry)
    named = ("app",) if entry.counts else ("app", "rule", "host")
    body = {
        "labels": {
            "alertname": ALERT,
            "finding": entry.name,
            "severity": entry.level,
            **{name: values[name] for name in named},
            **({DEPLOY: EXPECTED} if expected else {}),
        },
        "annotations": {
            **{name: values[name] for name in NOTED},
            "link": link_of(page, entry, values),
            **{
                f"{name}_{language}": text
                for language, texts in about.items()
                for name, text in texts.items()
            },
        },
    }
    return json.dumps(body, separators=(",", ":"))


def lists_of(alerts: Iterable[str]) -> list[str]:
    """
    Args:
        alerts: one section of a template per rule or monitor.

    Returns:
        As few JSON lists as the indexer takes. Each ends with an alert that is
        long over, because a template cannot leave out the last comma.
    """
    end = f"{json.dumps(RESOLVED, separators=(',', ':'))}]"
    lists, held = [], "["
    for one in alerts:
        if len(held) > 1 and len(held) + len(one) + len(end) > LARGEST:
            lists.append(held + end)
            held = "["
        held += one
    return [*lists, held + end]


def exceptions_of(
    listed: Iterable[Mapping[str, Any]], entries: Iterable[Entry], roles_dir: Path
) -> dict[str, list[dict[str, str]]]:
    """
    Args:
        listed: the exceptions of the inventory, each with ``rule``,
            ``application``, ``reason``, ``owner`` and the last day ``until``.
        entries: what :func:`told` returned.
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        Per title of a rule or monitor the ``application`` that sends no message
        and the day ``before`` which this holds.

    Raises:
        ValueError: an exception lacks something or names no rule or no role.
    """
    titles: dict[str, list[str]] = {}
    for entry in entries:
        titles.setdefault(entry.name, []).append(entry.title)
    roles = {path.name for path in roles_dir.iterdir()}
    found: dict[str, list[dict[str, str]]] = {}
    for one in listed:
        missing = [key for key in EXCEPTION if not one.get(key)]
        if missing or set(one) - set(EXCEPTION):
            raise ValueError(
                f"the exception {dict(one)} needs exactly {', '.join(EXCEPTION)}"
            )
        if one["rule"] not in titles:
            raise ValueError(
                f"the exception of {one['owner']} names the rule {one['rule']!r}, "
                f"which sends no message; known are {', '.join(sorted(titles))}"
            )
        if one["application"] not in roles:
            raise ValueError(
                f"the exception of {one['owner']} names the application "
                f"{one['application']!r}, which is no role"
            )
        last = dt.date.fromisoformat(str(one["until"]))
        before = (last + dt.timedelta(days=1)).isoformat()
        for title in titles[one["rule"]]:
            found.setdefault(title, []).append(
                {"application": one["application"], "before": before}
            )
    return found


def _action(
    name: str, channel: str, title: str, text: str, scope: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "name": name,
        "destination_id": channel,
        "throttle_enabled": False,
        "subject_template": {"source": title, "lang": "mustache"},
        "message_template": {"source": text, "lang": "mustache"},
        "action_execution_policy": {"action_execution_scope": scope},
    }


def to_alertmanager(
    texts: Texts, languages: Iterable[str], page: str, expected: Sequence[str]
) -> Write:
    """
    Args:
        texts: the texts of the roles.
        languages: the languages of all receivers.
        page: what :func:`link_of` takes.
        expected: the names of the rules and monitors a deploy raises by itself.

    Returns:
        What writes the actions of a monitor that tell the Alertmanager.
    """
    spoken = sorted(set(languages))

    def write(rows: Rows) -> list[dict[str, Any]]:
        alerts = [
            section(
                key,
                alert(
                    entry,
                    {one: texts.about(entry, one) for one in spoken},
                    page,
                    expected=entry.name in expected,
                )
                + ",",
            )
            for key, entry in rows
        ]
        return [
            _action(f"Alertmanager {number}", TO_ALERTMANAGER, ALERT, text, AT_ONCE)
            for number, text in enumerate(lists_of(alerts), 1)
        ]

    return write


def to_mail(texts: Texts, language: str, page: str, *, source: bool) -> Write:
    """
    Args:
        texts: the texts of the roles.
        language: the language of the receiver.
        page: what :func:`link_of` takes.
        source: what :func:`letter` takes.

    Returns:
        What writes the action of a monitor that sends one mail per new alert.
    """
    words = texts.words(language)

    def write(rows: Rows) -> list[dict[str, Any]]:
        titles, letters = [], []
        for key, entry in rows:
            values = values_of(entry) | texts.about(entry, language)
            values["link"] = link_of(page, entry, values)
            titles.append(section(key, f"{subject(values)} "))
            letters.append(section(key, f"{letter(words, values, source=source)}\n\n"))
        title, text = "".join(titles), "".join(letters)
        return [_action("Mail", TO_PERSON, title, text, ONCE_PER_ALERT)]

    return write


def watched(
    entries: Sequence[Entry],
    write: Write | None,
    minutes: int,
    excepted: Mapping[str, Sequence[Mapping[str, str]]],
) -> dict[str, Any]:
    """
    Args:
        entries: what :func:`told` returned.
        write: what :func:`to_alertmanager` or :func:`to_mail` returned, ``None``
            without a receiver.
        minutes: how long a finding is told after it was stored.
        excepted: what :func:`exceptions_of` returned.

    Returns:
        ``findings``: the monitor over the findings of the ``rules`` and of the
        ``others``, which are in no role, or ``None`` without a receiver.
        ``counted``: per title of a monitor its ``actions`` and what is
        ``excepted``.
    """
    rules = {f"r{n}": one for n, one in enumerate(entries) if not one.counts}
    others = {
        f"o{n}": Entry(WATCHER, OTHER, "", level, False, {})
        for n, level in enumerate(TOLD)
    }
    return {
        "findings": write
        and {
            "minutes": minutes,
            "rules": {key: one.title for key, one in rules.items()},
            "others": {key: one.level for key, one in others.items()},
            "actions": write([*rules.items(), *others.items()]),
            "excepted": {
                one.title: excepted[one.title]
                for one in rules.values()
                if one.title in excepted
            },
        },
        "counted": {
            one.title: {
                "actions": write([("all", one)]) if write else [],
                "excepted": excepted.get(one.title, []),
            }
            for one in entries
            if one.counts
        },
    }


def plan_of(
    roles: Iterable[str],
    roles_dir: Path,
    settings: Mapping[str, Any],
    page: str,
    *,
    alertmanager: tuple[str, Iterable[str]] | None = None,
    mail: tuple[Mapping[str, Any], str] | None = None,
) -> dict[str, Any]:
    """
    Args:
        roles: the roles whose content the manager holds.
        roles_dir: the ``roles/`` directory of a checkout.
        settings: ``services.manager.messages`` of the watcher.
        page: the address of the dashboard.
        alertmanager: ``<address>:<port>`` as the indexer reaches it, and the
            languages of its receivers.
        mail: the mail server and the receiver, used without an Alertmanager.

    Returns:
        ``channels`` by their id, the networks a webhook may not reach
        (``denied``, ``None`` leaves the ones of the indexer), how many hosts
        and sources are ``named``, whether a monitor ``waits`` a round before
        it tells somebody and what :func:`watched` returns.

    Raises:
        ValueError: what :func:`exceptions_of` raises.
    """
    entries, texts = told(roles, roles_dir), Texts(roles_dir)
    page = page.rstrip("/") + settings["page"]
    channels: dict[str, dict[str, Any]] = {}
    denied, write = None, None
    if alertmanager:
        address, languages = alertmanager
        channels = alertmanager_channels(address)
        denied = denied_except(settings["denied"], address.rpartition(":")[0])
        write = to_alertmanager(texts, languages, page, settings["expected"])
    elif mail:
        channels = mail_channels(mail[0], settings["account"], mail[1])
        inside = stays_inside(*mail)
        write = to_mail(texts, settings["language"], page, source=inside)
    excepted = exceptions_of(settings["exceptions"], entries, roles_dir)
    return {
        "channels": channels,
        "denied": denied,
        "named": int(settings["named"]),
        "waits": TO_PERSON in channels,
        **watched(entries, write, int(settings["minutes"]), excepted),
    }
