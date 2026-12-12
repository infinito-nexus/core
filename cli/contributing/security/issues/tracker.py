from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping


class Lifecycle(NamedTuple):
    """
    Args:
        key: maps the title of an open issue to the title its image is filed
            under now; issues sharing a key close as duplicates of the oldest,
            which takes the key as its title.
        stamp: renders the body an issue is filed with from its text, e.g.
            with a hidden sighting marker the comparison of bodies ignores.
        seen: ``(report, title) -> bool``, whether the report sighted the
            image of an issue it holds no rows for, so its stamp is renewed.
        stale: ``(title, issue) -> str | None``, the comment an issue the
            report neither sighted nor covers closes with; ``None`` keeps it.
        merge: ``(kept, duplicate) -> body``, the body the oldest issue of a
            key carries once a duplicate closes, e.g. with the newer
            sighting of the two, so ``stale`` judges the key as a whole.
    """

    key: Callable[[str], str]
    stamp: Callable[[str], str]
    seen: Callable[[Mapping[str, Any], str], bool]
    stale: Callable[[str, Mapping[str, Any]], str | None]
    merge: Callable[[Mapping[str, Any], Mapping[str, Any]], str]


class Tracker(NamedTuple):
    """
    Args:
        label: the one label that owns this family of vulnerability issues,
            carried by every issue of the family; a sync lists,
            updates and closes only issues of this label.
        color: the label colour.
        description: the label description.
        source: renders the line under the head line from the first row.
        artifact: where the rows the body leaves out are kept.
        gone: the comment an issue closes with.
        covers: ``(report, title) -> bool``, whether the report speaks for
            the issue of that title, so its absence may close it.
        live: ``report -> titles``, every image the report still scans or
            a role still pins, scanned clean or not, so its issue never
            closes as superseded; ``None`` when the report cannot tell,
            which supersedes nothing.
        lifecycle: re-keys, stamps and ages the open issues; ``None`` files
            every title as it is and closes only what ``covers`` speaks for.
    """

    label: str
    color: str
    description: str
    source: Callable[[Mapping[str, Any]], str]
    artifact: str
    gone: str
    covers: Callable[[Mapping[str, Any], str], bool]
    live: Callable[[Mapping[str, Any]], Collection[str] | None]
    lifecycle: Lifecycle | None
