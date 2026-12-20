from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

KEEP_MARKER = "nocheck: test-layout"
KINDS = ("unit", "integration", "lint", "external", "e2e")
LANGUAGES = {
    "python": (".py",),
    "php": (".php",),
    "javascript": (".js", ".mjs", ".cjs"),
    "ruby": (".rb",),
    "shell": (".sh",),
}
E2E_RUNNERS = {"playwright": "playwright", "test": "cli"}
TEST_NAMES = {
    "python": ("test_", ".py"),
    "php": ("", "Test.php"),
    "javascript": ("", ".test.js"),
    "ruby": ("", "_test.rb"),
}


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
    if parts[0] != "tests" or len(parts) < 5:
        return None
    kind = parts[1]
    if kind not in KINDS:
        return None
    if parts[2] in LANGUAGES and parts[3] == "roles":
        role, rest, language = parts[4], parts[5:], parts[2]
    elif parts[2] == "roles":
        role, rest, language = parts[3], parts[4:], "python"
    else:
        return None
    if role not in roles or not rest:
        return None
    return "/".join(("roles", role, "tests", kind, language, *rest))


def _e2e_relocation(parts: list[str], roles: frozenset[str]) -> str | None:
    if len(parts) < 5 or parts[1] not in roles or parts[2] != "files":
        return None
    runner = E2E_RUNNERS.get(parts[3])
    if runner is None:
        return None
    return "/".join(("roles", parts[1], "tests", "e2e", runner, *parts[4:]))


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
    if language not in TEST_NAMES:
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
