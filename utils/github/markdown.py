from __future__ import annotations

import re


def code_span(text: str) -> str:
    """
    Args:
        text: text a stranger wrote, such as a branch name or a path.

    Returns:
        it as one Markdown code span, in which no mention, link or HTML takes
        effect; every character that does not print shows as U+FFFD.
    """
    shown = "".join(char if char.isprintable() else "\ufffd" for char in text)
    longest = max((len(run) for run in re.findall("`+", shown)), default=0)
    fence = "`" * (longest + 1)
    return f"{fence} {shown} {fence}"
