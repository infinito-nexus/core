"""Helpers for reading per-role metadata that lives on the role's primary
service entity in `meta/services.yml`.

Both fields used to live nested inside `meta/main.yml.galaxy_info`:

  * ``run_after``  — project-specific role-load-order list.
  * ``lifecycle``  — maturity marker filtered by
    ``cli meta roles lifecycle``.

They live at
``meta/services.yml.<primary_entity>.{run_after,lifecycle}`` where
``<primary_entity>`` is the value returned by
:func:`utils.roles.entity.name.entity_name` for the role's directory
name.

Both helpers degrade gracefully:
  * ``[]`` / ``None`` when ``meta/services.yml`` is absent OR the field is
    absent on the primary entity.
  * Raise a clear error only when ``meta/services.yml`` exists and parses
    into a wrong-shape document (non-dict root, non-dict primary entry).
"""

from __future__ import annotations

import functools
import posixpath
import re
from pathlib import Path

import yaml

from utils.cache.yaml import load_yaml_any
from utils.github.variant.pools import ARCHITECTURES
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_TESTS

from . import PROJECT_ROOT

PathLike = str | Path

DEVICE_PATH = re.compile(r"/dev/[A-Za-z0-9._+/-]+")


class MetaServicesShapeError(ValueError):
    """Raised when ``meta/services.yml`` is malformed."""


def _read_meta_services(role_dir: Path) -> dict | None:
    services_path = role_dir / ROLE_FILE_META_SERVICES
    if not services_path.is_file():
        return None
    try:
        loaded = load_yaml_any(str(services_path))
    except yaml.YAMLError as exc:
        raise MetaServicesShapeError(
            f"{services_path} is not valid YAML: {exc}"
        ) from exc
    if loaded in (None, {}):
        return None
    if not isinstance(loaded, dict):
        raise MetaServicesShapeError(
            f"{services_path} must be a YAML mapping at the file root."
        )
    return loaded


def _read_meta_tests(role_dir: Path) -> dict | None:
    tests_path = role_dir / ROLE_FILE_META_TESTS
    if not tests_path.is_file():
        return None
    try:
        loaded = load_yaml_any(str(tests_path))
    except yaml.YAMLError as exc:
        raise MetaServicesShapeError(f"{tests_path} is not valid YAML: {exc}") from exc
    if loaded in (None, {}):
        return None
    if not isinstance(loaded, dict):
        raise MetaServicesShapeError(
            f"{tests_path} must be a YAML mapping at the file root."
        )
    return loaded


def _primary_entry(role_name: str, services: dict | None) -> dict | None:
    if not services:
        return None
    primary_entity = entity_name(role_name) or role_name
    entry = services.get(primary_entity)
    if entry is None:
        return None
    if not isinstance(entry, dict):
        raise MetaServicesShapeError(
            f"meta/services.yml entry for primary entity "
            f"'{primary_entity}' (role '{role_name}') must be a mapping; "
            f"got {type(entry).__name__}."
        )
    return entry


def get_role_run_after(role: PathLike, *, role_name: str | None = None) -> list[str]:
    """Return the role's ``run_after`` list (or ``[]`` when absent).

    ``role`` may be a role name (relative to ``roles/``) or an absolute
    path to a role directory. Pass ``role_name`` explicitly when
    ``role`` is an arbitrary path whose basename is not the canonical
    role name.
    """
    role_dir, name = _resolve_role(role, role_name)
    services = _read_meta_services(role_dir)
    primary = _primary_entry(name, services)
    if primary is None:
        return []
    raw = primary.get("run_after")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise MetaServicesShapeError(
            f"Invalid run_after type in meta/services.yml for role '{name}': "
            f"expected list, got {type(raw).__name__}."
        )
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise MetaServicesShapeError(
                f"Invalid run_after entry in meta/services.yml for role "
                f"'{name}': {item!r} (expected non-empty string)."
            )
        out.append(item.strip())
    return out


def get_role_guide_companions(
    role: PathLike, *, role_name: str | None = None
) -> list[str]:
    """Return the role ids the documented deploy has to name alongside this one.

    A role whose own asserts need something the dependency closure does not
    supply (a served model, a second backend) carries them here, because
    ``--include`` filters the generated inventory to the ids it is given
    literally: a provider pulled in as a dependency runs, but never joins
    ``group_names``, so a flag gated on that stays false and the deploy the
    README documents stops on the assert.
    """
    role_dir, name = _resolve_role(role, role_name)
    services = _read_meta_services(role_dir)
    primary = _primary_entry(name, services)
    if primary is None:
        return []
    raw = primary.get("guide_companions")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise MetaServicesShapeError(
            f"Invalid guide_companions type in meta/services.yml for role "
            f"'{name}': expected list, got {type(raw).__name__}."
        )
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise MetaServicesShapeError(
                f"Invalid guide_companions entry in meta/services.yml for role "
                f"'{name}': {item!r} (expected non-empty string)."
            )
        out.append(item.strip())
    return out


def get_role_lifecycle(role: PathLike, *, role_name: str | None = None) -> str | None:
    """Return the role's ``lifecycle`` string (or ``None`` when absent)."""
    role_dir, name = _resolve_role(role, role_name)
    services = _read_meta_services(role_dir)
    primary = _primary_entry(name, services)
    if primary is None:
        return None
    raw = primary.get("lifecycle")
    if raw is None:
        return None
    if isinstance(raw, dict):
        stage = raw.get("stage")
        return str(stage).strip().lower() if isinstance(stage, str) else None
    return str(raw).strip().lower() if isinstance(raw, str) else None


def get_role_garbage_collector(
    role: PathLike, *, role_name: str | None = None
) -> object:
    """Return the role's raw ``garbage_collector`` declaration, or ``None`` when absent.

    Args:
        role: role name below ``roles/`` or a role directory.
        role_name: canonical role name when ``role`` is an arbitrary path.

    Returns:
        The value of ``meta/services.yml.<primary_entity>.garbage_collector`` unvalidated;
        :mod:`utils.roles.garbage_collector` owns its schema.
    """
    role_dir, name = _resolve_role(role, role_name)
    primary = _primary_entry(name, _read_meta_services(role_dir))
    if primary is None:
        return None
    return primary.get("garbage_collector")


def get_role_provides(role: PathLike, *, role_name: str | None = None) -> str | None:
    """Return the service the role's primary entity ``provides`` (or ``None``)."""
    role_dir, name = _resolve_role(role, role_name)
    primary = _primary_entry(name, _read_meta_services(role_dir))
    if primary is None:
        return None
    raw = primary.get("provides")
    return raw.strip() if isinstance(raw, str) and raw.strip() else None


def get_role_ports(role: PathLike, scope: str, *, role_name: str | None = None) -> dict:
    """Return ``ports.<scope>`` of the role's primary entity, or ``{}``.

    Args:
        role: role name (relative to ``roles/``) or absolute role directory.
        scope: port scope, e.g. ``internal``.
        role_name: canonical role name when ``role`` is an arbitrary path.
    """
    role_dir, name = _resolve_role(role, role_name)
    primary = _primary_entry(name, _read_meta_services(role_dir))
    ports = (primary or {}).get("ports") or {}
    scoped = ports.get(scope) if isinstance(ports, dict) else None
    return scoped if isinstance(scoped, dict) else {}


MODES: tuple[str, ...] = ("compose", "swarm", "host")
"""Every deploy mode a role's primary entity may toggle. ``compose``/``swarm``
target stack roles (own container stack); ``host`` targets invokable roles that
configure the host instead of shipping a stack."""

DEPLOY_MODES: tuple[str, ...] = ("compose", "swarm")
"""The stack deploy modes the CI test-deploy matrix (get_role_skip) covers."""


def get_role_declared_modes(
    role: PathLike, *, role_name: str | None = None
) -> tuple[str, ...]:
    """Return the deploy modes the role names under ``modes``, in ``MODES``
    order, regardless of their ``enabled`` value.

    Empty when the role declares no ``modes`` block, which leaves the caller
    on its own default. A role that names a mode its stack shape would not
    imply (an injector asking for compose) is stating an intent, so the
    declaration outranks the shape.
    """
    role_dir, name = _resolve_role(role, role_name)
    primary = _primary_entry(name, _read_meta_services(role_dir))
    if primary is None:
        return ()
    modes = primary.get("modes")
    if modes is None:
        return ()
    if not isinstance(modes, dict):
        raise MetaServicesShapeError(
            f"Invalid modes type in meta/services.yml for role '{name}': "
            f"expected mapping, got {type(modes).__name__}."
        )
    return tuple(mode for mode in MODES if mode in modes)


def get_role_mode_enabled(
    role: PathLike, *, mode: str, role_name: str | None = None
) -> bool:
    """Return whether the role opts into deploy ``mode`` (``compose`` |
    ``swarm`` | ``host``).

    The SPOT is ``meta/services.yml.<primary_entity>.modes.<mode>.enabled``.
    A missing ``modes`` block, a missing ``<mode>`` entry, or a missing
    ``enabled`` key all mean the role participates in that mode (default
    ``True``)."""
    if mode not in MODES:
        raise ValueError(f"Unknown deploy mode {mode!r}; expected one of {MODES}.")
    role_dir, name = _resolve_role(role, role_name)
    services = _read_meta_services(role_dir)
    primary = _primary_entry(name, services)
    if primary is None:
        return True
    modes = primary.get("modes")
    if modes is None:
        return True
    if not isinstance(modes, dict):
        raise MetaServicesShapeError(
            f"Invalid modes type in meta/services.yml for role '{name}': "
            f"expected mapping, got {type(modes).__name__}."
        )
    entry = modes.get(mode)
    if entry is None:
        return True
    if not isinstance(entry, dict):
        raise MetaServicesShapeError(
            f"Invalid modes.{mode} type in meta/services.yml for role '{name}': "
            f"expected mapping, got {type(entry).__name__}."
        )
    enabled = entry.get("enabled")
    if enabled is None:
        return True
    if not isinstance(enabled, bool):
        raise MetaServicesShapeError(
            f"Invalid modes.{mode}.enabled in meta/services.yml for role "
            f"'{name}': expected bool, got {type(enabled).__name__}."
        )
    return enabled


def get_role_skip(role: PathLike, *, role_name: str | None = None) -> list[str]:
    """Return the deploy modes the role is excluded from in test-deploy
    discovery (e.g. ``[compose, swarm]``), or ``[]`` when it participates in
    all of them.

    Derived from ``meta/services.yml.<primary_entity>.modes.<mode>.enabled``:
    a mode is skipped iff its ``enabled`` flag is ``false``."""
    role_dir, name = _resolve_role(role, role_name)
    return [
        mode
        for mode in DEPLOY_MODES
        if not get_role_mode_enabled(role_dir, mode=mode, role_name=name)
    ]


def get_role_test_skips(
    role: PathLike, *, role_name: str | None = None, kind: str | None = None
) -> list[str]:
    """
    Args:
        role: role name or role directory.
        role_name: canonical name when ``role`` is a path with another basename.
        kind: a test kind block of ``meta/tests.yml`` (e.g. ``cli``) whose own
            ``skip`` names the outer deploy modes that kind of test does not
            run in, each drawn from ``DEPLOY_MODES``; ``None`` reads the
            role-level ``skip``, each drawn from ``MODES``.

    Returns:
        The modes whose TESTING ``skip`` deactivates, ``[]`` when absent;
        ``modes`` in ``meta/services.yml`` still states where the role RUNS."""
    role_dir, name = _resolve_role(role, role_name)
    tests = _read_meta_tests(role_dir)
    if tests is None:
        return []
    where = "skip" if kind is None else f"{kind}.skip"
    allowed = MODES if kind is None else DEPLOY_MODES
    section = tests if kind is None else tests.get(kind)
    if section is None:
        return []
    if not isinstance(section, dict):
        raise MetaServicesShapeError(
            f"Invalid {kind} in meta/tests.yml for role '{name}': "
            f"expected mapping, got {type(section).__name__}."
        )
    raw = section.get("skip")
    if raw is None:
        return []
    if not isinstance(raw, list) or any(m not in allowed for m in raw):
        raise MetaServicesShapeError(
            f"Invalid {where} in meta/tests.yml for role '{name}': {raw!r} "
            f"(expected a list drawn from {allowed})."
        )
    return [str(m) for m in raw]


def get_role_architectures(
    role: PathLike, *, role_name: str | None = None
) -> list[str]:
    """Return the CPU architectures the role can be deployed on, or ``[]`` when
    it declares none and takes whatever the CI rotation assigns.

    The SPOT is ``meta/services.yml.<primary_entity>.architectures``, next to
    ``modes``: both state what the role CAN do, which is why the deploy matrix
    narrows a row by them. ``meta/tests.yml`` is the other kind of statement -
    what CI should skip exercising - and an image that exists for one
    architecture only is not a testing preference.

    Raises:
        MetaServicesShapeError: the key is present but not a non-empty list of
            known architectures. An unknown value has to abort rather than
            narrow the row to nothing, which would drop the role out of the
            matrix while every run stayed green.
    """
    role_dir, name = _resolve_role(role, role_name)
    primary = _primary_entry(name, _read_meta_services(role_dir))
    if primary is None:
        return []
    raw = primary.get("architectures")
    if raw is None:
        return []
    if (
        not isinstance(raw, list)
        or not raw
        or any(value not in ARCHITECTURES for value in raw)
    ):
        raise MetaServicesShapeError(
            f"Invalid architectures in meta/services.yml for role '{name}': "
            f"{raw!r} (expected a non-empty list drawn from {ARCHITECTURES})."
        )
    return [str(value) for value in raw]


def get_role_built_services(
    role: PathLike, *, role_name: str | None = None
) -> list[str]:
    """Args:
        role: the role directory or name.
        role_name: the role name when ``role`` is a directory under another name.

    Returns:
        The sorted keys of ``meta/services.yml`` whose image the role builds
        itself (``custom``). Their pinned image is only the build's base, so its
        published architectures bound, but do not state, where the built image
        runs.
    """
    role_dir, _name = _resolve_role(role, role_name)
    services = _read_meta_services(role_dir) or {}
    return sorted(
        str(key)
        for key, entry in services.items()
        if isinstance(entry, dict) and entry.get("custom")
    )


def _is_device_list(raw: object) -> bool:
    """Args:
        raw: the value of ``requires_devices``.

    Returns:
        Whether it is a non-empty list of distinct, normalised paths below ``/dev``.
    """
    if not isinstance(raw, list) or not raw:
        return False
    if not all(isinstance(item, str) for item in raw):
        return False
    return len(set(raw)) == len(raw) and all(
        DEVICE_PATH.fullmatch(item) and posixpath.normpath(item) == item for item in raw
    )


def get_role_requires_devices(
    role: PathLike, *, role_name: str | None = None
) -> list[str]:
    """Args:
        role: role name below ``roles/`` or a role directory.
        role_name: canonical role name when ``role`` is an arbitrary path.

    Returns:
        The host devices ``meta/services.yml.<primary_entity>.requires_devices``
        names, or ``[]`` when the role declares none. A present key that is not a
        non-empty list of distinct paths below ``/dev`` raises
        :class:`MetaServicesShapeError`.
    """
    role_dir, name = _resolve_role(role, role_name)
    primary = _primary_entry(name, _read_meta_services(role_dir))
    if primary is None:
        return []
    raw = primary.get("requires_devices")
    if raw is None:
        return []
    if not _is_device_list(raw):
        raise MetaServicesShapeError(
            f"Invalid requires_devices in meta/services.yml for role '{name}': "
            f"{raw!r} (expected a non-empty list of distinct device paths below "
            f"/dev, such as [/dev/kvm])."
        )
    return list(raw)


def get_role_placement(role: PathLike, *, role_name: str | None = None) -> str | None:
    """Return the role's ``placement`` string (or ``None`` when absent)."""
    role_dir, name = _resolve_role(role, role_name)
    services = _read_meta_services(role_dir)
    primary = _primary_entry(name, services)
    if primary is None:
        return None
    raw = primary.get("placement")
    if raw is None:
        return None
    return str(raw).strip()


@functools.cache
def _roles_with_placement(base_key: str, placement: str) -> tuple[str, ...]:
    matches: list[str] = []
    for role_dir in sorted(Path(base_key).iterdir()):
        if not role_dir.is_dir():
            continue
        try:
            value = get_role_placement(role_dir, role_name=role_dir.name)
        except MetaServicesShapeError:
            continue
        if value == placement:
            matches.append(role_dir.name)
    return tuple(matches)


def iter_roles_with_placement(
    placement: str, *, roles_dir: PathLike | None = None
) -> list[str]:
    """Sorted role names whose primary entity declares ``placement: <placement>``."""
    if not placement:
        return []
    base = Path(roles_dir) if roles_dir is not None else PROJECT_ROOT / "roles"
    if not base.is_dir():
        return []
    return list(_roles_with_placement(str(base.resolve()), placement))


def _resolve_role(role: PathLike, role_name: str | None) -> tuple[Path, str]:
    role_path = Path(role)
    if role_path.is_absolute() or role_path.parts[:1] == (".",):
        role_dir = role_path.resolve()
    else:
        repo_root = PROJECT_ROOT
        role_dir = repo_root / "roles" / str(role)
    name = role_name or role_dir.name
    return role_dir, name
