from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

SURFACES = ("bar", "dashboard")
AREAS = ("header", "footer")
PASSTHROUGH = ("description", "target", "onclick", "identifier", "anchor")
TARGETS = ("url", "children", "onclick", "identifier")


class MenuDefinitionError(ValueError):
    pass


@dataclass(frozen=True)
class MenuScope:
    """
    Args:
        surface: ``bar`` or ``dashboard``; entries of the other surface drop out.
        deployed: the application ids deployed on the host.
        url_of: maps an application id to its base URL.
        in_network: moves a URL of the instance into the network of the page.
        fits_frame: whether the page may show the URL of an application in
            its frame.
        sources: computed child lists by name, e.g. ``applications``.
    """

    surface: str
    deployed: frozenset[str]
    url_of: Callable[[str], str]
    in_network: Callable[[str], str]
    fits_frame: Callable[[str, str], bool]
    sources: dict[str, list[dict]]


def _require(spec: dict, key: str, where: str) -> Any:
    if key not in spec:
        raise MenuDefinitionError(f"{where}: missing key '{key}'")
    return spec[key]


def _surfaces(spec: dict, where: str, inherited: tuple[str, ...] | None) -> tuple:
    if "surfaces" not in spec:
        if inherited is None:
            raise MenuDefinitionError(f"{where}: missing key 'surfaces'")
        return inherited
    surfaces = tuple(spec["surfaces"])
    unknown = sorted(set(surfaces) - set(SURFACES))
    if unknown:
        raise MenuDefinitionError(f"{where}: unknown surfaces {unknown}")
    return surfaces


def _gated_out(spec: dict, deployed: frozenset[str]) -> bool:
    application = spec.get("application")
    if application and application not in deployed:
        return True
    requires = spec.get("requires")
    return bool(requires) and not deployed.intersection(requires)


def _is_true(value: Any) -> bool:
    return str(value).strip().lower() == "true"


def _kept(spec: dict, scope: MenuScope, surfaces: tuple) -> bool:
    if spec.get("enabled") is False or scope.surface not in surfaces:
        return False
    signs_in = spec.get("sign_in", {})
    if scope.surface in signs_in and not _is_true(signs_in[scope.surface]):
        return False
    return not _gated_out(spec, scope.deployed)


def _url(spec: dict, scope: MenuScope) -> str:
    if "url" in spec:
        url = str(spec["url"] or "")
        return scope.in_network(url) if url and "frame" in spec else url
    application = spec.get("application")
    if not application:
        return ""
    return scope.url_of(application) + str(spec.get("path", ""))


def _iframe(spec: dict, url: str, scope: MenuScope) -> bool:
    wanted = _is_true(spec.get("iframe", True))
    if "frame" not in spec:
        return wanted
    return wanted and scope.fits_frame(spec["frame"], url)


def _area(spec: dict, where: str) -> str:
    area = _require(spec, "area", where)
    if area not in AREAS:
        raise MenuDefinitionError(f"{where}: area '{area}' is not one of {AREAS}")
    return area


def _head(entry_id: str, spec: dict, with_area: bool, where: str) -> dict[str, Any]:
    if "label" not in spec and "name" not in spec:
        raise MenuDefinitionError(f"{where}: missing key 'label'")
    entry: dict[str, Any] = {"id": entry_id, "icon": _require(spec, "icon", where)}
    entry.update({key: spec[key] for key in ("label", "name") if key in spec})
    if with_area:
        entry["area"] = _area(spec, where)
    entry.update({key: spec[key] for key in PASSTHROUGH if key in spec})
    return entry


def _children(
    spec: dict, scope: MenuScope, surfaces: tuple[str, ...], where: str
) -> list[dict]:
    children = _level(spec.get("children") or {}, scope, surfaces, where)
    if "source" not in spec:
        return children
    name = spec["source"]
    if name not in scope.sources:
        raise MenuDefinitionError(f"{where}: unknown source '{name}'")
    return children + list(scope.sources[name])


def _entry(
    entry_id: str,
    spec: dict,
    scope: MenuScope,
    inherited: tuple[str, ...] | None,
    where: str,
) -> dict | None:
    surfaces = _surfaces(spec, where, inherited)
    if not _kept(spec, scope, surfaces):
        return None
    entry = _head(entry_id, spec, inherited is None and "dashboard" in surfaces, where)
    url = _url(spec, scope)
    if url:
        entry["url"] = url
    if "iframe" in spec or (url and "frame" in spec):
        entry["iframe"] = _iframe(spec, url, scope)
    children = _children(spec, scope, surfaces, where)
    if children:
        entry["children"] = children
    if not any(entry.get(key) for key in TARGETS):
        return None
    return entry


def _order(item: tuple[str, Any], where: str) -> tuple[int, str]:
    entry_id, spec = item
    if not isinstance(spec, dict):
        raise MenuDefinitionError(f"{where}.{entry_id}: an entry is a mapping")
    order = _require(spec, "order", f"{where}.{entry_id}")
    if isinstance(order, bool) or not isinstance(order, int):
        raise MenuDefinitionError(f"{where}.{entry_id}: order must be an integer")
    return order, entry_id


def _level(
    entries: dict,
    scope: MenuScope,
    inherited: tuple[str, ...] | None,
    where: str,
) -> list[dict]:
    kept = []
    for entry_id, spec in sorted(entries.items(), key=lambda item: _order(item, where)):
        entry = _entry(entry_id, spec, scope, inherited, f"{where}.{entry_id}")
        if entry is not None:
            kept.append(entry)
    return kept


def resolve(entries: dict, scope: MenuScope, where: str) -> list[dict]:
    """
    Args:
        entries: entry id mapped to its spec, as ``services.menu.entries`` holds it.
        scope: the surface, the deployed applications, the URL and frame
            lookups and the computed sources the entries resolve against.
        where: path of ``entries`` named in errors.

    Returns:
        The kept entries in ascending ``order``. An entry drops out when it is
        switched off, belongs to the other surface, stands on a surface whose
        ``sign_in`` is off, names an undeployed
        ``application``, deploys none of its ``requires``, or ends without a
        URL, a child, an ``onclick`` or an ``identifier``.

    Raises:
        MenuDefinitionError: an entry misses a required key or holds an
            unknown surface, area or source.
    """
    if scope.surface not in SURFACES:
        raise MenuDefinitionError(f"unknown surface '{scope.surface}'")
    return _level(entries, scope, None, where)
