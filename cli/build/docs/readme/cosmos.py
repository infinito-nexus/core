"""Derive a Cosmos mermaid flowchart from every role's ``meta/services.yml``.

The role box lists EVERY service the role declares. Around it:

  Dependencies  roles this role consumes, on the left. A consumption is a
                service whose ``enabled``/``shared`` flag names another role
                (``'<role>' in group_names``), whose key matches another
                role's ``provides`` (provision) name, or whose key is another
                role's own primary service key while both flags are on.
  Dependents    roles that consume THIS role, on the right. The mirror of the
                above: another role names this one, or declares a service keyed
                by this role's ``provides`` name (e.g. web-app-keycloak
                ``provides: sso`` and every role with an ``sso`` service).
                An in-tree role never lists a pulled role (``web-app-cst-*``
                or one carrying a pull marker) here: Git ignores pulled
                roles, so a tracked README never names one.

``provides`` matching runs in both directions, so a provider (e.g. openldap
``provides: ldap``) is picked up even when the consuming flag uses a
``groups[...]`` form the ``group_names`` regex cannot read.

Primary-key matching covers the mandatory relationship, where the consumer
pins the provider on unconditionally (``enabled: true, shared: true``) and no
``group_names`` reference is left to read — web-svc-asset consuming
web-svc-file's ``file`` is the canonical case.

Edge style encodes the flag: a solid edge is a fixed (literal ``true``)
relationship, a dashed edge is variable (a ``{{ ... }}`` conditional), and a
red ``0..0`` edge is one the role turns off (``enabled`` and ``shared`` both
literally ``false``) — the relationship exists in the metadata but carries
nothing at deploy time.

``run_after`` is deliberately NOT read: it is a deploy-ordering hint, not a
runtime dependency. The wider cosmos (federation peers, external bridged
networks) cannot be derived from metadata and is left for the author to add.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from pathlib import Path

from utils.cache.yaml import load_yaml_any
from utils.roles.applications.services.registry import (
    build_role_to_primary_service_key,
    build_service_registry_from_roles_dir,
    is_explicit_truth,
)
from utils.roles.custom import is_pulled
from utils.roles.deploy import role_deploy_modes
from utils.roles.mapping import ROLE_FILE_META_MAIN, ROLE_FILE_META_SERVICES
from utils.symbol_glossary import to_emoji

_GROUP_DEP_RE = re.compile(r"'([a-z0-9][a-z0-9-]*)'\s+in\s+group_names")
_OFF_STROKE = "red"
_MERMAID_RESERVED = {
    "call",
    "class",
    "click",
    "default",
    "end",
    "graph",
    "style",
    "subgraph",
}


def _node_id(raw: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_]", "_", raw)
    if not safe or safe[0].isdigit():
        safe = f"n_{safe}"
    if safe in _MERMAID_RESERVED:
        safe = f"{safe}_n"
    return safe


def _flag_kind(entry: dict) -> str | None:
    """Classify a service's enablement: ``fixed``, ``variable`` or ``None``.

    fixed     at least one of enabled/shared is a literal bool.
    variable  at least one is a ``{{ ... }}`` string (conditional).
    None      neither enabled nor shared is present.
    """
    present = [entry.get("enabled"), entry.get("shared")]
    present = [v for v in present if v is not None]
    if not present:
        return None
    return "variable" if any(isinstance(v, str) for v in present) else "fixed"


def _group_refs(entry: dict) -> set[str]:
    refs: set[str] = set()
    for flag in (entry.get("enabled"), entry.get("shared")):
        if isinstance(flag, str):
            refs.update(_GROUP_DEP_RE.findall(flag))
    return refs


def _provides_of(services: dict) -> set[str]:
    out: set[str] = set()
    for entry in services.values():
        if isinstance(entry, dict):
            prov = entry.get("provides")
            if isinstance(prov, str) and prov.strip():
                out.add(prov.strip())
    return out


@functools.lru_cache(maxsize=1)
def _roles_meta(roles_root_str: str) -> dict[str, dict]:
    """Load and cache every role's ``meta/services.yml`` mapping once."""
    roles_root = Path(roles_root_str)
    meta: dict[str, dict] = {}
    for role_dir in sorted(roles_root.iterdir()):
        services_path = role_dir / ROLE_FILE_META_SERVICES
        if not (role_dir.is_dir() and services_path.is_file()):
            continue
        loaded = load_yaml_any(str(services_path), default_if_missing={})
        meta[role_dir.name] = loaded if isinstance(loaded, dict) else {}
    return meta


@functools.lru_cache(maxsize=1)
def _primary_key_providers(roles_root_str: str) -> dict[str, str]:
    """Map each role's own primary service key to that role."""
    registry = build_service_registry_from_roles_dir(Path(roles_root_str))
    return {
        key: role for role, key in build_role_to_primary_service_key(registry).items()
    }


def _pins_provider_on(entry: dict) -> bool:
    """True when a consumer keeps a service on unconditionally, the shape a
    mandatory dependency takes once no ``group_names`` reference is left."""
    return is_explicit_truth(entry.get("enabled")) and is_explicit_truth(
        entry.get("shared")
    )


@functools.lru_cache(maxsize=1)
def _roles_ansible_deps(roles_root_str: str) -> dict[str, set[str]]:
    """Every role's ``meta/main.yml`` ``dependencies`` (string or
    ``{role: ...}`` entries), cached once."""
    roles_root = Path(roles_root_str)
    deps: dict[str, set[str]] = {}
    for role_dir in sorted(roles_root.iterdir()):
        main_path = role_dir / ROLE_FILE_META_MAIN
        if not (role_dir.is_dir() and main_path.is_file()):
            continue
        loaded = load_yaml_any(str(main_path), default_if_missing={})
        raw = loaded.get("dependencies") if isinstance(loaded, dict) else None
        names: set[str] = set()
        for entry in raw or []:
            if isinstance(entry, str):
                names.add(entry)
            elif isinstance(entry, dict) and isinstance(entry.get("role"), str):
                names.add(entry["role"])
        deps[role_dir.name] = names
    return deps


def _entry_kind(entry: dict) -> str:
    """Classify one consumed service: ``off`` when the consumer turns it off,
    otherwise the flag's own fixed/variable shape."""
    if _service_stopped(entry):
        return "off"
    return _flag_kind(entry) or "fixed"


def _consumption_kind(
    services: dict,
    provider_role: str,
    provider_provides: set[str],
    provider_primary_key: str | None = None,
) -> str | None:
    """Return how ``services`` consumes ``provider_role`` (fixed/variable/off/None)."""
    kinds: list[str] = []
    for key, entry in services.items():
        if not isinstance(entry, dict):
            continue
        if provider_role in _group_refs(entry):
            kinds.append("variable")
        elif key in provider_provides or (
            key == provider_primary_key and _pins_provider_on(entry)
        ):
            kinds.append(_entry_kind(entry))
    if not kinds:
        return None
    for kind in ("variable", "fixed"):
        if kind in kinds:
            return kind
    return "off"


def _edge(src: str, dst: str, kind: str) -> str:
    if kind == "variable":
        return f'    {src} -. "0..1" .-> {dst}'
    if kind == "off":
        return f'    {src} -- "0..0" --> {dst}'
    return f'    {src} -- "1:1" --> {dst}'


_EDGE_PRECEDENCE = {"off": 0, "fixed": 1, "variable": 2}


def _merge_edges(edges: list[tuple[str, str, str]]) -> dict[tuple[str, str], str]:
    """Collapse duplicate ``(src, dst)`` edges; the liveliest kind wins, so a
    relationship one service turns off still shows as on where another keeps it."""
    merged: dict[tuple[str, str], str] = {}
    for src, dst, kind in edges:
        pair = (src, dst)
        if (
            pair not in merged
            or _EDGE_PRECEDENCE[kind] > _EDGE_PRECEDENCE[merged[pair]]
        ):
            merged[pair] = kind
    return merged


@functools.lru_cache(maxsize=1)
def _mode_markers(roles_root_str: str) -> dict[str, str]:
    """Map each role to its deploy-mode emoji marker via the shared resolver."""
    roles_root = Path(roles_root_str)
    return {
        name: "".join(
            to_emoji(mode)
            for mode, enabled in role_deploy_modes(roles_root / name, name).items()
            if enabled
        )
        for name in _roles_meta(roles_root_str)
    }


def _role_label(name: str, markers: dict[str, str]) -> str:
    marker = markers.get(name, "")
    return f"{name} {marker}" if marker else name


def _service_stopped(entry: dict) -> bool:
    """True for a service explicitly turned off: ``enabled`` and ``shared``
    both literally ``false``."""
    return entry.get("enabled") is False and entry.get("shared") is False


def derive_cosmos_mermaid(role_dir: Path, role_name: str) -> str:
    """Return a mermaid ``flowchart`` source (no code fences) for the role."""
    role_dir = Path(role_dir)
    roles_root = str(role_dir.parent)
    meta = _roles_meta(roles_root)
    graph = _Graph(
        roles_dir=role_dir.parent,
        role_name=role_name,
        meta=meta,
        provides={name: _provides_of(svc) for name, svc in meta.items()},
        providers=_primary_key_providers(roles_root),
        ansible_deps=_roles_ansible_deps(roles_root),
        markers=_mode_markers(roles_root),
    )
    services = _services_of(graph, role_dir)
    dep_edges = _dependencies(graph, services)
    gear_deps = _gear_deps(graph)
    dpt_kind, gear_dependents = _dependents(graph, services)
    lines = [
        "flowchart LR",
        *_group_lines(
            graph,
            ("deps", "Dependencies", "dep"),
            {edge[0] for edge in dep_edges} | gear_deps,
            gear_deps,
        ),
        *_role_lines(graph, services),
        *_group_lines(
            graph, ("dependents", "Dependents", "dpt"), set(dpt_kind), gear_dependents
        ),
    ]
    anchor = _anchor(services, role_name)
    lines.extend(_edge_lines(_pairs(dep_edges, gear_deps, dpt_kind, anchor)))
    return "\n".join(lines)


@dataclass(frozen=True)
class _Graph:
    roles_dir: Path
    role_name: str
    meta: dict[str, dict]
    provides: dict[str, set[str]]
    providers: dict[str, str]
    ansible_deps: dict[str, set[str]]
    markers: dict[str, str]


def _dependencies(graph: _Graph, services: dict) -> list[tuple[str, str, str]]:
    return [
        edge
        for key, entry in services.items()
        if isinstance(entry, dict)
        for edge in _entry_deps(graph, key, entry)
    ]


def _gear_deps(graph: _Graph) -> set[str]:
    return {
        dep
        for dep in graph.ansible_deps.get(graph.role_name, set())
        if dep != graph.role_name and dep in graph.meta
    }


def _pairs(
    dep_edges: list[tuple[str, str, str]],
    gear_deps: set[str],
    dpt_kind: dict[str, str],
    anchor: list[str],
) -> tuple[dict[tuple[str, str], str], ...]:
    gear_edges = [
        (f"dep_{_node_id(r)}", f"svc_{_node_id(s)}", "fixed")
        for r in gear_deps
        for s in anchor[:1]
    ]
    dep_pairs = _merge_edges(
        [(f"dep_{_node_id(r)}", f"svc_{_node_id(k)}", kind) for r, k, kind in dep_edges]
        + gear_edges
    )
    dpt_pairs = _merge_edges(
        [
            (f"svc_{_node_id(s)}", f"dpt_{_node_id(o)}", dpt_kind[o])
            for o in sorted(dpt_kind)
            for s in anchor
        ]
    )
    return dep_pairs, dpt_pairs


def _services_of(graph: _Graph, role_dir: Path) -> dict:
    services = graph.meta.get(graph.role_name)
    if services is not None:
        return services
    services_path = role_dir / ROLE_FILE_META_SERVICES
    loaded = (
        load_yaml_any(str(services_path), default_if_missing={})
        if services_path.is_file()
        else {}
    )
    return loaded if isinstance(loaded, dict) else {}


def _entry_deps(graph: _Graph, key: str, entry: dict) -> list[tuple[str, str, str]]:
    edges = [
        (ref, key, "variable")
        for ref in _group_refs(entry)
        if ref != graph.role_name and ref in graph.meta
    ]
    edges.extend(
        (provider, key, _entry_kind(entry))
        for provider, provs in graph.provides.items()
        if provider != graph.role_name and key in provs
    )
    pinned = _pinned_provider(graph, key, entry)
    if pinned is not None:
        edges.append((pinned, key, _entry_kind(entry)))
    return edges


def _pinned_provider(graph: _Graph, key: str, entry: dict) -> str | None:
    pinned = graph.providers.get(key)
    if pinned and pinned != graph.role_name and pinned in graph.meta:
        return pinned if _pins_provider_on(entry) else None
    return None


def _dependents(graph: _Graph, services: dict) -> tuple[dict[str, str], set[str]]:
    my_provides = _provides_of(services)
    my_primary_key = next(
        (k for k, r in graph.providers.items() if r == graph.role_name), None
    )
    dpt_kind: dict[str, str] = {}
    gear_dependents: set[str] = set()
    for other, other_services in graph.meta.items():
        if _hidden(graph, other):
            continue
        kind = _consumption_kind(
            other_services, graph.role_name, my_provides, my_primary_key
        )
        if graph.role_name in graph.ansible_deps.get(other, set()):
            gear_dependents.add(other)
            kind = kind or "fixed"
        if kind is not None:
            dpt_kind[other] = kind
    return dpt_kind, gear_dependents


def _hidden(graph: _Graph, other: str) -> bool:
    return other == graph.role_name or (
        is_pulled(graph.roles_dir, other)
        and not is_pulled(graph.roles_dir, graph.role_name)
    )


def _anchor(services: dict, role_name: str) -> list[str]:
    providing_services = [
        key
        for key, entry in services.items()
        if isinstance(entry, dict) and isinstance(entry.get("provides"), str)
    ]
    return providing_services or (list(services)[:1] if services else [role_name])


def _group_lines(
    graph: _Graph, header: tuple[str, str, str], roles: set[str], gear: set[str]
) -> list[str]:
    if not roles:
        return []
    group_id, title, prefix = header
    icon = to_emoji("role_dependency")
    return [
        f"    subgraph {group_id} [{title}]",
        *(
            f'        {prefix}_{_node_id(r)}["{_role_label(r, graph.markers)}'
            f'{f" {icon}" if r in gear else ""}"]'
            for r in sorted(roles)
        ),
        "    end",
    ]


def _role_lines(graph: _Graph, services: dict) -> list[str]:
    lines = [f"    subgraph role [{_role_label(graph.role_name, graph.markers)}]"]
    if services:
        for key, entry in services.items():
            stopped = isinstance(entry, dict) and _service_stopped(entry)
            label = f"{key} {to_emoji('disabled')}" if stopped else key
            lines.append(f'        svc_{_node_id(key)}["{label}"]')
    else:
        lines.append(f'        svc_{_node_id(graph.role_name)}["{graph.role_name}"]')
    lines.append("    end")
    return lines


def _edge_lines(groups: tuple[dict[tuple[str, str], str], ...]) -> list[str]:
    lines: list[str] = []
    emitted: list[str] = []
    for pairs in groups:
        for (src, dst), kind in sorted(pairs.items()):
            lines.append(_edge(src, dst, kind))
            emitted.append(kind)
    off_edges = [str(i) for i, kind in enumerate(emitted) if kind == "off"]
    if off_edges:
        lines.append(f"    linkStyle {','.join(off_edges)} stroke:{_OFF_STROKE};")
    return lines
