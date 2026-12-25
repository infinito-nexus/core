from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

KEEP_MARKER = "nocheck: test-layout"
HISTORY = ("docs/requirements/", "docs/architecture/decisions/", "CHANGELOG", "locale/")
STATIC_KINDS = ("unit", "integration", "lint", "external")
KINDS = (*STATIC_KINDS, "e2e")
LANGUAGES = {
    "python": (".py",),
    "php": (".php",),
    "javascript": (".js", ".mjs", ".cjs"),
    "ruby": (".rb",),
    "shell": (".sh",),
}
E2E_RUNNERS = {"playwright": "playwright", "test": "cli"}
_END = r"(?=[/\s'\"`)\]:,.]|$)"
TEST_NAMES = {
    "python": ("test_", ".py"),
    "php": ("", "Test.php"),
    "javascript": ("", ".test.js"),
    "ruby": ("", "_test.rb"),
}


def below_tests(rel: str) -> list[str]:
    """
    Args:
        rel: a path relative to the repository root, ``/``-separated.

    Returns:
        its segments below ``tests/`` or ``roles/<role>/tests/``, the test
        kind first, or an empty list when it lies elsewhere.
    """
    parts = rel.split("/")
    if parts[0] == "roles":
        parts = parts[2:]
    return parts[1:] if parts[:1] == ["tests"] else []


def is_static_test_path(rel: str) -> bool:
    """
    Args:
        rel: a path relative to the repository root, ``/``-separated.

    Returns:
        Whether it lies under ``tests/``, or under ``roles/<role>/tests/`` in
        a kind of ``STATIC_KINDS``. A deploy ships and runs the ``e2e`` tests
        of a role, so they count as role code: a scan that leaves out tests
        still reads them, and a change to them still redeploys the role.
    """
    below = below_tests(rel)
    return bool(below) and (rel.startswith("tests/") or below[0] in STATIC_KINDS)


def languages_of(kind: str) -> tuple[str, ...]:
    """
    Args:
        kind: a test kind of ``KINDS``.

    Returns:
        the folder names allowed below ``roles/<role>/tests/<kind>/``.
    """
    if kind == "e2e":
        return tuple(sorted(E2E_RUNNERS.values()))
    return tuple(LANGUAGES)


def relocation(rel: str, roles: frozenset[str]) -> str | None:
    """
    Args:
        rel: a repository-relative POSIX path.
        roles: the directory names under ``roles/``.

    Returns:
        the role-local path a single-role test at ``rel`` belongs at, or
        ``None`` when ``rel`` is no test at an old location: a cross-role
        test, a role-local test, or no test at all.
    """
    parts = rel.split("/")
    if parts[0] == "roles":
        return _e2e_relocation(parts, roles)
    if parts[0] != "tests" or len(parts) < 5 or parts[1] not in KINDS:
        return None
    start = 3 if parts[2] in LANGUAGES else 2
    if "roles" not in parts[start:-2]:
        return None
    at = parts.index("roles", start)
    role = role_name(parts[at + 1], roles)
    if role is None:
        return None
    language = parts[2] if start == 3 else "python"
    rest = (*parts[start:at], *parts[at + 2 :])
    return "/".join(("roles", role, "tests", parts[1], language, *rest))


def role_name(folder: str, roles: frozenset[str]) -> str | None:
    """
    Args:
        folder: a folder name below an old ``tests/<kind>/[<language>/]roles/``.
        roles: the directory names under ``roles/``.

    Returns:
        the role ``folder`` names, also in its Python package spelling with
        ``_`` for ``-``, or ``None`` when it names no role.
    """
    if folder in roles:
        return folder
    hyphenated = folder.replace("_", "-")
    return hyphenated if hyphenated in roles else None


def _e2e_relocation(parts: list[str], roles: frozenset[str]) -> str | None:
    if len(parts) < 5 or parts[1] not in roles or parts[2] != "files":
        return None
    runner = E2E_RUNNERS.get(parts[3])
    if runner is None:
        return None
    return "/".join(("roles", parts[1], "tests", "e2e", runner, *parts[4:]))


def old_reference(roles: frozenset[str]) -> re.Pattern[str]:
    """
    Args:
        roles: the directory names under ``roles/``.

    Returns:
        a pattern matching every spelling of an old test directory: a path or
        dotted module prefix
        ``tests/<kind>/[<language>/][<topic>/]roles/<role>``, whose language
        may be a ``*`` or ``**`` glob and whose role may be spelled with ``_``
        for ``-``, a role-relative ``files/{playwright,test}`` that no
        ``tests/unit/<language>/`` mirror holds, and that directory spelled
        as quoted path segments such as ``"files" / "test"`` or
        ``"files", "test"``, also across lines.
        :func:`role_local` turns a match into its role-local spelling.
    """
    spellings = roles | {name.replace("-", "_") for name in roles}
    role = "|".join(sorted(map(re.escape, spellings), key=len, reverse=True))
    tree = (
        rf"tests(?P<sep>[/.])(?P<kind>{'|'.join(KINDS)})(?P=sep)"
        rf"(?:(?P<language>{'|'.join(LANGUAGES)}|\*{{1,2}})(?P=sep))?"
        rf"(?P<topic>(?:[\w-]+(?P=sep))*?)roles(?P=sep)(?P<role>{role}){_END}"
    )
    runners = "|".join(E2E_RUNNERS)
    segments = rf'"files"(?P<segsep>\s*[/,]\s*)"(?P<segment>{runners})"'
    mirrored = "".join(rf"(?<!/{language}/)" for language in LANGUAGES)
    return re.compile(
        rf"{tree}|(?<![\w.-]){mirrored}files/(?P<runner>{runners})(?=[/\s'\"`)\]:,]|$)"
        rf"|{segments}"
    )


def role_local(match: re.Match[str]) -> str:
    """
    Args:
        match: a match of :func:`old_reference`.

    Returns:
        the role-local spelling of the matched old test directory.
    """
    if match["role"]:
        sep = match["sep"]
        return sep.join(
            (
                "roles",
                match["role"].replace("_", "-"),
                "tests",
                match["kind"],
                match["language"] or "python",
                *match["topic"].split(sep)[:-1],
            )
        )
    if match["runner"]:
        return f"tests/e2e/{E2E_RUNNERS[match['runner']]}"
    if runner := match["segment"]:
        quoted = ("tests", "e2e", E2E_RUNNERS[runner])
        return match["segsep"].join(f'"{part}"' for part in quoted)
    raise ValueError(match[0])


def misplaced(rels: Iterable[str], roles: frozenset[str]) -> dict[str, str]:
    """
    Args:
        rels: repository-relative POSIX paths.
        roles: the directory names under ``roles/``.

    Returns:
        every path of ``rels`` at an old location, mapped to its role-local
        path.
    """
    return {rel: new for rel in rels if (new := relocation(rel, roles)) is not None}


def layout_error(rel: str) -> str | None:
    """
    Args:
        rel: a repository-relative POSIX path.

    Returns:
        why a path under ``roles/<role>/tests/`` breaks the kind and language
        grammar, or ``None`` when it fits or lies elsewhere.
    """
    parts = rel.split("/")
    if len(parts) < 4 or parts[0] != "roles" or parts[2] != "tests":
        return None
    kind = parts[3]
    if kind not in KINDS:
        return f"'{kind}' is no test kind; use one of {', '.join(KINDS)}"
    if len(parts) < 6:
        return f"put it below roles/<role>/tests/{kind}/<language>/"
    language = parts[4]
    if language not in languages_of(kind):
        allowed = ", ".join(languages_of(kind))
        return f"'{language}' is no folder of tests/{kind}/; use one of {allowed}"
    return _name_error(language, parts[-1])


def _name_error(language: str, name: str) -> str | None:
    if language not in LANGUAGES:
        return None
    for other, suffixes in LANGUAGES.items():
        if (
            other != language
            and other in TEST_NAMES
            and name.endswith(suffixes)
            and _is_test_name(other, name)
        ):
            return f"a {other} test belongs below {other}/, not {language}/"
    return None


def _is_test_name(language: str, name: str) -> bool:
    prefix, suffix = TEST_NAMES[language]
    return name.startswith(prefix) and name.endswith(suffix)
