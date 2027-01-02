from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING, Any, NamedTuple

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.content import (
    FOLDER,
    RUNBOOKS,
    files_of,
    integration_of,
    page_of,
)
from utils.roles.applications.wazuh.monitoring import WATCHER

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from pathlib import Path

APPLICATION = "service.name"
NAMED_FIRST = f"{{{{ {APPLICATION} }}}}: "
LEVELS = ("informational", "low", "medium", "high", "critical")
WITH_PAGE = LEVELS[LEVELS.index("medium") :]
HEADINGS = (
    "What it means",
    "How urgent it is",
    "Three checks",
    "How to stop it",
    "Known false alarms",
)
CHECKS = HEADINGS[2]
CHECKS_PER_PAGE = 3
OF_THE_ENGINE = "docker."
NAMES_OF_THE_ENGINE = ("com.docker", "dockerd", "/var/lib/docker")
OWASP = "owasp.yml"
CATEGORIES = tuple(f"A{number:02}" for number in range(1, 11))

_POWERS = {
    "privileged": re.compile(
        r"^\s*privileged:\s*[\"']?(?:true|yes)|--privileged\b",
        re.IGNORECASE | re.MULTILINE,
    ),
    "host-network": re.compile(
        r"network_mode:\s*[\"']?host\b|^\s*name:\s*[\"']?host[\"']?\s*$"
        r"|--net(?:work)?(?:[=\s\"',]|\\n)+(?:-\s+)?[\"']?host\b",
        re.MULTILINE,
    ),
    "host-processes": re.compile(
        r"^\s*pid:\s*[\"']?host\b|--pid[=\s\"',]+(?:-\s+)?[\"']?host\b", re.MULTILINE
    ),
    "host-admin": re.compile(
        r"^\s*-\s*[\"']?(?:CAP_)?SYS_ADMIN\b|cap_add:\s*(?:\[|-)\s*[\"']?ALL\b"
        r"|--cap-add[=\s\"',]+(?:-\s+)?[\"']?(?:(?:CAP_)?SYS_ADMIN|ALL)\b",
        re.MULTILINE,
    ),
    "container-socket": re.compile(
        r"docker\.sock:|source:\s*\S*/docker\.sock|=\s*[\"']\S*/docker\.sock[\"']$"
        r"|^\s*source:\s*[\"']?/(?:run|var|var/run)?[\"']?\s*$"
        r"|[\"'\s=]/(?:run|var|var/run)?:/",
        re.MULTILINE,
    ),
}
_PLACES = ("templates", "meta", "files", "tasks", "vars")
_STARTS_CONTAINERS = {".yml", ".py", ".sh"}


class Entry(NamedTuple):
    """One rule or monitor of a role.

    Args:
        role: the role that brings it.
        name: the path of the rule below ``rules/`` without its suffix, or the
            name of the monitor.
        title: what a finding or an alert is called.
        level: how urgent it is.
        counts: whether it is a monitor.
        body: the whole of it.
    """

    role: str
    name: str
    title: str
    level: str
    counts: bool
    body: Mapping[str, Any]


def _monitors(folder: Path) -> list[dict[str, Any]]:
    listed = folder / "monitors.yml"
    return load_yaml_any(str(listed)) if listed.is_file() else []


def entries_of(roles_dir: Path) -> list[Entry]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        Every rule and every monitor of every role.
    """
    found = []
    for folder in sorted(roles_dir.glob(f"*/{FOLDER}")):
        role = folder.relative_to(roles_dir).parts[0]
        for name, path in files_of(folder / "rules", ".yml").items():
            body = load_yaml_any(str(path))
            title = body["metadata"]["title"]
            found.append(Entry(role, name, title, body["level"], False, body))
        found += [
            Entry(role, one["name"], one["title"], one["severity"], True, one)
            for one in _monitors(folder)
        ]
    return found


def _fields(body: Mapping[str, Any]) -> Iterator[str]:
    for name, chosen in body["detection"].items():
        if name != "condition":
            for part in chosen if isinstance(chosen, list) else [chosen]:
                yield from part


def _page_errors(path: Path) -> list[str]:
    parts = re.split(r"^## (.+)$", read_text(str(path)), flags=re.MULTILINE)
    sections = dict(zip(parts[1::2], parts[2::2], strict=True))
    if tuple(sections) != HEADINGS:
        return [f"has the headings {list(sections)}, not {list(HEADINGS)}"]
    errors = [
        f"{name!r} is empty" for name, text in sections.items() if not text.strip()
    ]
    steps = re.findall(r"^\d+\. ", sections[CHECKS], flags=re.MULTILINE)
    if len(steps) != CHECKS_PER_PAGE:
        errors.append(f"{CHECKS!r} holds {len(steps)} numbered steps")
    return errors


def _counted(fields: Mapping[str, Any], monitor: Mapping[str, Any]) -> bool:
    """
    Args:
        fields: what a sample says the decoders write.
        monitor: an entry of ``monitors.yml``.

    Returns:
        Whether the monitor counts the line, with each field it counts per.
    """
    for key, wanted in monitor["where"].items():
        field, _, way = key.partition("|")
        value = fields.get(field)
        if way:
            meets = str(value or "").startswith(wanted)
        else:
            meets = value in (wanted if isinstance(wanted, list) else [wanted])
        if not meets:
            return False
    return all(fields.get(field) for field in monitor["per"])


def _nearly(entry: Entry, sample: Mapping[str, Any]) -> bool:
    """
    Args:
        entry: a rule.
        sample: an entry of ``samples.yml``.

    Returns:
        Whether the rule reads a field of the line besides its application and
        still must not find it.
    """
    read = {field.partition("|")[0] for field in _fields(entry.body)} - {APPLICATION}
    named = {field.partition("|")[0] for field in sample.get("fields", {})}
    return entry.title not in sample.get("rules", ()) and bool(read & named)


def _entry_errors(
    entry: Entry, folder: Path, samples: Sequence[Mapping[str, Any]]
) -> Iterator[str]:
    shown = {title for sample in samples for title in sample.get("rules", ())}
    lines = [sample.get("fields", {}) for sample in samples]
    if entry.level not in LEVELS:
        yield f"has the level {entry.level!r}"
    if entry.counts:
        if entry.body["per"][:1] != [APPLICATION]:
            yield f"counts per {entry.body['per']}: the first field has to be {APPLICATION}"
        if any(field.startswith(OF_THE_ENGINE) for field in entry.body["where"]):
            yield f"reads a field of {OF_THE_ENGINE}*"
        if not any(_counted(fields, entry.body) for fields in lines):
            yield "counts no line of samples.yml with every field it needs"
    else:
        if (
            entry.level in WITH_PAGE
            and not entry.title.removeprefix(NAMED_FIRST).strip()
        ):
            yield "names no event in its title"
        if entry.level in WITH_PAGE and not entry.title.startswith(NAMED_FIRST):
            yield f"has a title that does not begin with {NAMED_FIRST!r}"
        if any(field.startswith(OF_THE_ENGINE) for field in _fields(entry.body)):
            yield f"reads a field of {OF_THE_ENGINE}*"
        if entry.title not in shown:
            yield "is found by no line of samples.yml"
        if not any(_nearly(entry, sample) for sample in samples):
            yield "has no line in samples.yml it reads and must not find"
    page = page_of(folder, entry.name)
    if page.is_file():
        yield from (f"{entry.name}.md: {error}" for error in _page_errors(page))
    elif entry.counts or entry.level in WITH_PAGE:
        yield f"has no page {RUNBOOKS}/{entry.name}.md"


def ruleset_errors(
    roles_dir: Path, limits: Mapping[str, int], shares: Mapping[str, int]
) -> list[str]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.
        limits: how many ``monitors`` the manager holds, and how many rules the
            integration of all roles (``shared_rules``) and every other one
            (``rules``) may have.
        shares: how many monitors each integration may bring.

    Returns:
        One line per rule, monitor or page that breaks the contract.
    """
    entries = entries_of(roles_dir)
    integrations = {
        role: integration_of(role, roles_dir)["metadata"]["title"]
        for role in {entry.role for entry in entries}
    }
    errors = []
    for role in sorted(integrations):
        folder = roles_dir / role / FOLDER
        listed = folder / "samples.yml"
        samples = load_yaml_any(str(listed)) if listed.is_file() else []
        own = [entry for entry in entries if entry.role == role]
        for entry in own:
            errors += [
                f"{role}/{entry.name} {error}"
                for error in _entry_errors(entry, folder, samples)
            ]
        names = Counter(entry.name for entry in own)
        errors += [f"{role}/{name} exists twice" for name in names if names[name] > 1]
        errors += [
            f"{role}: {RUNBOOKS}/{page}.md belongs to no rule and no monitor"
            for page in files_of(folder / RUNBOOKS, ".md")
            if page not in names
        ]
    titles = Counter(entry.title for entry in entries)
    errors += [
        f"the title {title!r} exists twice" for title in titles if titles[title] > 1
    ]

    shared = integration_of(WATCHER, roles_dir)["metadata"]["title"]
    for counts, most in (
        (False, lambda title: limits["shared_rules" if title == shared else "rules"]),
        (True, lambda title: shares.get(title, 0)),
    ):
        held = Counter(
            integrations[entry.role] for entry in entries if entry.counts is counts
        )
        kind = "monitors" if counts else "rules"
        errors += [
            f"{title} has {held[title]} {kind}, {most(title)} are allowed"
            for title in sorted(held)
            if held[title] > most(title)
        ]
    if sum(shares.values()) > limits["monitors"]:
        errors.append(
            f"the shares add up to {sum(shares.values())} monitors, the manager "
            f"holds {limits['monitors']}"
        )
    return errors


def engine_errors(roles_dir: Path) -> list[str]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        One line per file below ``files/wazuh/`` that names something only
        Docker writes, which another container engine does not have.
    """
    return [
        f"{path.relative_to(roles_dir)} names {name}"
        for path in sorted(roles_dir.glob(f"*/{FOLDER}/**/*"))
        if path.is_file()
        for name in NAMES_OF_THE_ENGINE
        if name in read_text(str(path))
    ]


def owasp_errors(roles_dir: Path) -> list[str]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        One line per category of the OWASP Top 10 that names neither a rule or
        monitor nor the reason why no line shows it.
    """
    table = load_yaml_any(str(roles_dir / WATCHER / FOLDER / OWASP))
    errors = [f"{key} is no category" for key in table if key not in CATEGORIES]
    known = {(entry.role, entry.name) for entry in entries_of(roles_dir)}
    for category in CATEGORIES:
        entry = table.get(category, {})
        seen = [
            (role, name)
            for role, names in entry.get("seen_by", {}).items()
            for name in names
        ]
        if bool(seen) == bool(entry.get("reason")):
            errors.append(f"{category} needs either seen_by or a reason")
        errors += [
            f"{category} names {role}/{name}, which does not exist"
            for role, name in seen
            if (role, name) not in known
        ]
    return errors


def power_errors(roles_dir: Path, declared: Mapping[str, list[str]]) -> list[str]:
    """
    Args:
        roles_dir: the ``roles/`` directory of a checkout.
        declared: what the containers of a role may do beyond their borders.

    Returns:
        One line per right a role gives its containers without being declared,
        and per declared right no container of the role has.
    """
    found: dict[str, set[str]] = {}
    for place in _PLACES:
        for path in roles_dir.glob(f"*/{place}/**/*"):
            if not (_STARTS_CONTAINERS & set(path.suffixes)) or not path.is_file():
                continue
            text = read_text(str(path))
            role = path.relative_to(roles_dir).parts[0]
            found.setdefault(role, set()).update(
                power for power, form in _POWERS.items() if form.search(text)
            )
    errors = []
    for role in sorted(found.keys() | declared.keys()):
        has, may = found.get(role, set()), set(declared.get(role, ()))
        errors += [
            f"{role} has {one}, which is not declared" for one in sorted(has - may)
        ]
        errors += [f"{role} is declared to have {one}" for one in sorted(may - has)]
    return errors
