from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence


def term(key: str, **args: Any) -> dict[str, Any]:
    """
    Args:
        key: text block key of a vocabulary term, e.g. ``purpose_account``.
        **args: values of the ``{name}`` placeholders its text carries.

    Returns:
        A cell or argument the renderer translates.
    """
    return {"term": key, "args": args} if args else {"term": key}


def terms(keys: list[str]) -> dict[str, list[str]]:
    """
    Args:
        keys: text block keys joined into one cell.

    Returns:
        A cell the renderer translates and joins.
    """
    return {"terms": list(keys)}


def country(code: str) -> dict[str, str]:
    """
    Args:
        code: ISO 3166-1 alpha-2 code.

    Returns:
        A cell or argument the renderer replaces by the name of the country.
    """
    return {"country": code}


def para(key: str, **args: Any) -> dict[str, Any]:
    """
    Args:
        key: text block key; its English text carries ``{name}`` placeholders.
        **args: placeholder values, literal strings, :func:`term` or
            :func:`country` cells.

    Returns:
        A paragraph block.
    """
    return {"p": key, "args": args}


def lines(values: list[str]) -> dict[str, list[str]]:
    """
    Args:
        values: literal lines, e.g. a postal address.

    Returns:
        A block of lines, never translated.
    """
    return {"lines": [value for value in values if value]}


def link(href: str, label: str) -> dict[str, str]:
    """
    Args:
        href: target address.
        label: literal label.

    Returns:
        A link block.
    """
    return {"link": href, "label": label}


def items(paragraphs: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """
    Args:
        paragraphs: :func:`para` blocks shown as a bullet list.

    Returns:
        A list block.
    """
    return {"list": paragraphs}


def table(head: list[str], rows: list[list[Any]]) -> dict[str, Any]:
    """
    Args:
        head: text block keys of the column headings.
        rows: cells, literal strings or :func:`term` / :func:`terms` cells.

    Returns:
        A table block.
    """
    return {"table": {"head": head, "rows": rows}}


def statement(text: str) -> dict[str, list[str]]:
    """
    Args:
        text: text the inventory supplies; blank lines separate paragraphs.

    Returns:
        A block of literal paragraphs.
    """
    return {"text": [part.strip() for part in text.split("\n\n") if part.strip()]}


def section(
    anchor: str,
    heading: str,
    blocks: list[dict[str, Any]],
    *,
    further: Sequence[str] = (),
    **args: Any,
) -> dict[str, Any]:
    """
    Args:
        anchor: ``id`` of the section on the page.
        heading: text block key of the heading.
        blocks: the section's blocks.
        further: other ids that lead to the same section.
        **args: placeholder values of the heading.

    Returns:
        A section.
    """
    return {
        "id": anchor,
        "further": list(further),
        "heading": heading,
        "args": args,
        "blocks": blocks,
    }
