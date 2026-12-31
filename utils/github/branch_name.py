from __future__ import annotations

import re
from typing import NamedTuple


class Form(NamedTuple):
    case: str
    form: str
    example: str


KEBAB = r"[a-z0-9]+(?:-[a-z0-9]+)*"
TOPIC = rf"{KEBAB}(?:/{KEBAB})*"
AUTOFIX = "alert-autofix"

PATTERNS = {
    "feature": rf"feature/{TOPIC}",
    "fix": rf"fix/{KEBAB}/{TOPIC}",
    "update": rf"update/{TOPIC}",
    "chore": rf"chore/{TOPIC}",
    "documentation": rf"documentation/{TOPIC}",
    "agent": rf"agent/{TOPIC}",
    AUTOFIX: rf"{AUTOFIX}-[0-9]+",
    "dependabot": r"dependabot/.+",
}

FORMS = (
    Form("General feature", "feature/<topic>", "feature/ldap-integration"),
    Form(
        "Role feature",
        "feature/<role>/<topic>",
        "feature/web-app-matomo/ldap-integration",
    ),
    Form("General fix", "fix/<topic>/<ticket-id>", "fix/dns-resolution/taiga-123"),
    Form(
        "Role fix",
        "fix/<role>/<topic>/<ticket-id>",
        "fix/web-app-matomo/login-redirect/taiga-789",
    ),
    Form("General update", "update/<topic>", "update/docker-image-versions"),
    Form("Chore", "chore/<topic>", "chore/update-docker-image-versions"),
    Form("Alert autofix", f"{AUTOFIX}-<alert-id>", f"{AUTOFIX}-261"),
    Form("Documentation", "documentation/<topic>", "documentation/contributing-setup"),
    Form("Agent", "agent/<topic>", "agent/improve-commit-instructions"),
    Form(
        "Dependabot",
        "dependabot/<ecosystem>/<dependency>",
        "dependabot/pip/requests-2.32.0",
    ),
)

SCOPE_PREFIXES = {
    "agents": ("agent",),
    "documentation": ("documentation",),
    "full": ("feature", "fix", "update", "chore", "dependabot", AUTOFIX),
}

UNKNOWN_PREFIX = "The part before the first `/` is none of the allowed prefixes."
NO_TOPIC = "A topic must follow the prefix and the `/`."
NO_KEBAB = (
    "Every part after the prefix may hold only lowercase letters, digits and "
    "single hyphens between them."
)
NO_TICKET = "A `fix` branch needs a topic and a ticket, separated by a `/`."

_WRITTEN_AS = {
    "feat": "feature",
    "features": "feature",
    "bug": "fix",
    "bugfix": "fix",
    "hotfix": "fix",
    "doc": "documentation",
    "docs": "documentation",
    "agents": "agent",
}
_FREE_TOPIC = tuple(
    prefix for prefix in PATTERNS if prefix not in (AUTOFIX, "dependabot")
)


def matched_prefix(name: str) -> str | None:
    """
    Args:
        name: a branch name.

    Returns:
        the prefix whose pattern the whole name matches, ``None`` when it
        matches none.
    """
    return next(
        (prefix for prefix, pattern in PATTERNS.items() if re.fullmatch(pattern, name)),
        None,
    )


def broken_rule(name: str) -> str | None:
    """
    Args:
        name: a branch name.

    Returns:
        the rule it breaks as one sentence that repeats nothing of the name,
        ``None`` when it breaks none.
    """
    if matched_prefix(name) is not None:
        return None
    prefix, _, topic = name.partition("/")
    if prefix not in PATTERNS or prefix == AUTOFIX:
        return UNKNOWN_PREFIX
    if not topic:
        return NO_TOPIC
    if not re.fullmatch(TOPIC, topic):
        return NO_KEBAB
    return NO_TICKET


def suggested_name(name: str, number: int) -> str:
    """
    Args:
        name: a branch name that breaks the rule.
        number: the pull request it belongs to, the ticket of a fix without one.

    Returns:
        a name close to it that breaks no rule and has no fewer parts. An
        unknown prefix stays as the first part of a feature.
    """
    prefix, _, topic = name.partition("/")
    lowered = prefix.lower()
    known = _WRITTEN_AS.get(lowered, lowered)
    if known not in _FREE_TOPIC:
        known, topic = "feature", name
    kebab = (re.sub(r"[^a-z0-9]+", "-", part.lower()) for part in topic.split("/"))
    parts = [part.strip("-") or "topic" for part in kebab]
    if known == "fix" and len(parts) == 1:
        parts.append(f"pr-{number}")
    return "/".join([known, *parts])
