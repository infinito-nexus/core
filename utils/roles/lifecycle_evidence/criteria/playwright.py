from __future__ import annotations

import re
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.roles.lifecycle_evidence.model import FAILED, MET, Criterion, role_file
from utils.roles.mapping import ROLE_FILE_PLAYWRIGHT_SPEC

if TYPE_CHECKING:
    from pathlib import Path

ENV_TEMPLATE = "templates/playwright.env.j2"
SPEC = ROLE_FILE_PLAYWRIGHT_SPEC
SPEC_DIR = ROLE_FILE_PLAYWRIGHT_SPEC.rpartition("/")[0]
ALPHA_FILES = (ENV_TEMPLATE, SPEC)
TEST_CALL = re.compile(r"(?<![\w$.])test\s*\(")
EXPECT_CALL = re.compile(r"(?<![\w$.])expect(?:\.\w+)*\s*\(")
QUOTES = "'\"`"


def spec_files(role_dir: Path) -> list[Path]:
    """
    Args:
        role_dir: the role directory.

    Returns:
        Every JavaScript file below ``tests/e2e/playwright/``, sorted.
    """
    return sorted((role_dir / SPEC_DIR).rglob("*.js"))


def _skip(text: str, index: int) -> int:
    char = text[index]
    if char in QUOTES:
        end = index + 1
        while end < len(text) and text[end] != char:
            end += 2 if text[end] == "\\" else 1
        return end + 1
    pair = text[index : index + 2]
    if pair == "//":
        end = text.find("\n", index)
        return len(text) if end < 0 else end
    if pair == "/*":
        end = text.find("*/", index + 2)
        return len(text) if end < 0 else end + 2
    return index


def call_body(text: str, open_paren: int) -> str:
    """
    Args:
        text: JavaScript source.
        open_paren: the index of a call's opening parenthesis.

    Returns:
        The call from that parenthesis to its matching closing one, string
        literals and comments skipped; the rest of *text* when it never
        closes. A regular expression literal holding a quote or a parenthesis
        can still shift the match, which this textual reading accepts.
    """
    depth = 0
    index = open_paren
    while index < len(text):
        skipped = _skip(text, index)
        if skipped != index:
            index = skipped
            continue
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return text[open_paren : index + 1]
        index += 1
    return text[open_paren:]


def asserting_test(text: str) -> bool:
    """
    Args:
        text: JavaScript source.

    Returns:
        Whether a ``test(`` call in it holds an ``expect(`` call (``expect``
        modifiers such as ``expect.soft(`` included) in its own body.
    """
    return any(
        EXPECT_CALL.search(call_body(text, match.end() - 1))
        for match in TEST_CALL.finditer(text)
    )


def playwright_criterion(role_dir: Path) -> Criterion:
    """
    Args:
        role_dir: the role directory.

    Returns:
        The ``playwright`` criterion: met when the role ships both the env
        template and the spec, and a ``test(`` call in the spec or in a module
        beside it below ``tests/e2e/playwright/`` asserts with ``expect(`` in its
        own body. An assertion only a helper makes does not count.
    """
    links = tuple(role_file(role_dir, rel) for rel in ALPHA_FILES)
    missing = [rel for rel in ALPHA_FILES if not (role_dir / rel).is_file()]
    if missing:
        return Criterion("playwright", FAILED, f"missing {', '.join(missing)}", links)
    asserting = [p for p in spec_files(role_dir) if asserting_test(read_text(str(p)))]
    if not asserting:
        return Criterion(
            "playwright",
            FAILED,
            f"no test() below {SPEC_DIR}/ calls expect() in its own body",
            links,
        )
    shown = tuple(
        role_file(role_dir, p.relative_to(role_dir).as_posix()) for p in asserting
    )
    return Criterion(
        "playwright",
        MET,
        f"ships {' and '.join(ALPHA_FILES)}, and {len(asserting)} spec file(s) "
        "hold a test() asserting with expect()",
        tuple(dict.fromkeys(links + shown)),
    )
