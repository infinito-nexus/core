"""Place the custom roles an inventory declares under ``roles/`` and remove them again.

A pull stages every declared role in a work directory outside ``roles/``
and checks it before the first entry of ``roles/`` changes, so a refused
pull leaves ``roles/`` as it was. A pull or clean only ever replaces or
removes the directories the pull placed itself, whose marker names them.

Both hold an exclusive lock under the work directory, so two of them on
one checkout never interleave, and clear what an interrupted run left
there. They swap entries by rename and delete the old copies only after
the swap, so an interrupt never leaves a declared role missing.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from yaml import YAMLError

from utils.cache.yaml import load_yaml_tagged
from utils.roles.custom import (
    MANIFEST_FILE,
    CustomRoleError,
    deprecation_warning,
    is_custom,
    manifest_version,
)
from utils.roles.mapping import ROLE_FILE_META_MAIN, ROLE_FILE_VARS_MAIN

from .checkout.exclude import update_exclude
from .declaration import PINNED_BY_ANY_REGISTRY, read_declarations
from .fork import core_warning, kept_warning
from .inventory import is_host_list
from .manifest import read_manifest
from .marker import (
    MARKER_FILE,
    custom_entries,
    describe_origin,
    is_placed,
    placed_roles,
    provenance,
    replaced_pin,
    write_marker,
)
from .source import check, local_text, stage

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from .declaration import Source

LOCK_FILE = ".lock"
_LEFT = "left in place, the pull did not place it"


def pull(inventory: Path | None, roles_dir: Path, work_dir: Path) -> list[str]:
    """Place the external roles the registry bundles, the unbundled registry
    roles *inventory* names, and the private roles it declares.

    Every placed path is written into ``.git/info/exclude``; each
    ``web-app-cst-*`` role prints one deprecation warning on stderr. So
    does each fork that was not made for this core, and each fork a pull
    without an inventory keeps.

    Args:
        inventory: the inventory file or directory, whose ``source`` or
            ``fork`` of a role overrides the registry's and whose dropped
            roles are removed; ``None`` or an inline host list such as
            ``localhost,`` only places the registry's roles that are missing
            or pinned differently and removes nothing.
        roles_dir: the ``roles/`` of the core checkout that runs the deploy;
            the registry is the ``meta/official_roles.yml`` beside it.
        work_dir: staging directory outside ``roles_dir`` on its filesystem.

    Returns:
        One line per placed, kept or removed role, naming its source and
        resolved commit, and one per external-role entry the pull left
        alone.

    Raises:
        CustomRoleError: naming the group, or the file, that stops the run.
    """
    registry, errors = read_manifest(roles_dir.parent / MANIFEST_FILE, roles_dir)
    pinned = registry.pinned
    if inventory is None or is_host_list(inventory):
        _refuse(errors)
        _warn_deprecated(pinned)
        lines = _excluded(roles_dir, _sync(pinned, roles_dir, work_dir))
        for role in filter(replaced_pin, placed_roles(roles_dir)):
            _warn(kept_warning(role, role.name in pinned))
        return lines
    if not inventory.exists():
        raise CustomRoleError(
            f"inventory {inventory} is neither a file nor a directory"
        )
    declared, inventory_errors = read_declarations(
        inventory, roles_dir, pinned, registry.sources, registry.unbundled
    )
    _refuse([*errors, *inventory_errors])
    declared = {**pinned, **declared}
    _warn_deprecated(declared)
    if not declared and not custom_entries(roles_dir):
        return []
    unchanged = _unchanged(declared, roles_dir)
    if unchanged is not None:
        return _excluded(roles_dir, unchanged)
    with _locked(work_dir):
        return _excluded(roles_dir, _place(declared, roles_dir, work_dir, prune=True))


def clean(roles_dir: Path, work_dir: Path) -> list[str]:
    """Remove every external role the pull placed, and its exclude line, and nothing else.

    Args:
        roles_dir: the role search directory.
        work_dir: staging directory outside ``roles_dir`` on its filesystem.

    Returns:
        One line per external-role entry: removed, or left in place because
        the pull did not place it.
    """
    with _locked(work_dir):
        entries = custom_entries(roles_dir)
        placed = [entry for entry in entries if is_placed(entry)]
        holders: list[Path] = []
        try:
            _rename_all(
                [(entry, _retired(entry, work_dir, holders)) for entry in placed]
            )
            _exclude(roles_dir, (), [entry.name for entry in placed])
        finally:
            _discard(holders)
    return [
        f"{entry.name}: removed" if entry in placed else f"{entry.name}: {_LEFT}"
        for entry in entries
    ]


def _refuse(errors: list[str]) -> None:
    if errors:
        raise CustomRoleError("\n".join(dict.fromkeys(errors)))


def _excluded(roles_dir: Path, lines: list[str]) -> list[str]:
    placed = [entry.name for entry in custom_entries(roles_dir) if is_placed(entry)]
    _exclude(roles_dir, placed, ())
    return lines


def _exclude(roles_dir: Path, added: Iterable[str], removed: Iterable[str]) -> None:
    try:
        update_exclude(roles_dir, added, removed)
    except OSError as exc:
        _warn(
            f"[WARN] cannot update the placed roles in the Git exclude file ({exc}); "
            "git status is off for them until a pull can write it"
        )


def _warn(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def _warn_deprecated(groups: Iterable[str]) -> None:
    for group in sorted(filter(is_custom, groups)):
        _warn(deprecation_warning(group))


def _sync(pinned: dict[str, Source], roles_dir: Path, work_dir: Path) -> list[str]:
    if not any(_due(roles_dir / group, source) for group, source in pinned.items()):
        return _kept(pinned, roles_dir)
    with _locked(work_dir):
        due = {
            group: source
            for group, source in pinned.items()
            if _due(roles_dir / group, source)
        }
        kept = _kept([group for group in pinned if group not in due], roles_dir)
        placed = _place(due, roles_dir, work_dir, prune=False) if due else []
    return sorted([*kept, *placed])


def _kept(groups: Iterable[str], roles_dir: Path) -> list[str]:
    return [
        f"{group}: kept as placed, {describe_origin(roles_dir / group)}"
        for group in sorted(groups)
    ]


def _unchanged(declared: dict[str, Source], roles_dir: Path) -> list[str] | None:
    current = all(
        source.pinned_commit is not None
        and is_placed(roles_dir / group)
        and provenance(roles_dir / group) == source.provenance(source.pinned_commit)
        for group, source in declared.items()
    )
    undeclared = [
        entry for entry in custom_entries(roles_dir) if entry.name not in declared
    ]
    if not current or any(is_placed(entry) for entry in undeclared):
        return None
    return sorted(
        [
            *_kept(declared, roles_dir),
            *(f"{entry.name}: {_LEFT}" for entry in undeclared),
        ]
    )


def _due(entry: Path, source: Source) -> bool:
    if not is_placed(entry):
        return True
    recorded = provenance(entry)
    return bool(
        PINNED_BY_ANY_REGISTRY.search(recorded)
    ) and recorded != source.provenance(str(source.pinned_commit))


def _place(
    declared: dict[str, Source], roles_dir: Path, work_dir: Path, prune: bool
) -> list[str]:
    undeclared = _checked(declared, roles_dir, prune)
    lines: list[str] = []
    staged: list[tuple[Path, Path]] = []
    holders: list[Path] = []
    try:
        for group, source in sorted(declared.items()):
            staging = _holder(work_dir, group, holders) / group
            target = roles_dir / group
            lines.append(_staged(source, staging, target))
            staged.append((staging, target))
        for _staging, target in staged:
            _check_target(target)
        dropped = [entry for entry in undeclared if is_placed(entry)]
        _exclude(roles_dir, sorted(declared), ())
        _rename_all(_moves(dropped, staged, work_dir, holders))
        _exclude(roles_dir, (), [entry.name for entry in dropped])
    finally:
        _discard(holders)
    return sorted([*lines, *_outcomes(undeclared, dropped)])


def _checked(declared: dict[str, Source], roles_dir: Path, prune: bool) -> list[Path]:
    entries = custom_entries(roles_dir)
    for group, source in sorted(declared.items()):
        check(group, source, entries, roles_dir)
        _check_target(roles_dir / group)
    if not prune:
        return []
    return [entry for entry in entries if entry.name not in declared]


def _outcomes(undeclared: list[Path], dropped: list[Path]) -> list[str]:
    return [
        f"{entry.name}: removed, the inventory no longer declares it"
        if entry in dropped
        else f"{entry.name}: {_LEFT}"
        for entry in undeclared
    ]


def _staged(source: Source, staging: Path, target: Path) -> str:
    group = target.name
    origin = stage(group, source, staging)
    _check_role(group, source.label("path"), staging)
    write_marker(
        staging,
        group,
        origin.provenance,
        origin.version,
        origin.commit,
        source.replaced,
    )
    if source.replaces is not None:
        core = target.parent.parent
        running = manifest_version(lambda name: local_text(core / name))
        if warning := core_warning(group, origin.core, running):
            _warn(warning)
    return f"{group}: {describe_origin(staging)}"


def _moves(
    dropped: list[Path],
    staged: list[tuple[Path, Path]],
    work_dir: Path,
    holders: list[Path],
) -> list[tuple[Path, Path]]:
    moves = [(entry, _retired(entry, work_dir, holders)) for entry in dropped]
    for staging, target in staged:
        if os.path.lexists(target):
            moves.append((target, _retired(target, work_dir, holders)))
        moves.append((staging, target))
    return moves


def _check_target(target: Path) -> None:
    if target.is_symlink():
        raise CustomRoleError(
            f"{target.name}: {target} is a symbolic link to {target.readlink()}, "
            f"not a role the pull placed; remove the link (rm {target}) and pull again"
        )
    if target.exists() and not is_placed(target):
        raise CustomRoleError(
            f"{target.name}: {target} was not placed by a pull (its {MARKER_FILE} "
            "does not name it); the pull never replaces it, remove it by hand"
        )


def _check_role(group: str, path: str, staged: Path) -> None:
    if (staged / MARKER_FILE).is_symlink():
        raise CustomRoleError(
            f"{group}: {path} {MARKER_FILE} is a symbolic link; the pull "
            "refuses a source that could redirect the marker it writes"
        )
    if not (staged / ROLE_FILE_META_MAIN).is_file():
        raise CustomRoleError(
            f"{group}: {path} holds no {ROLE_FILE_META_MAIN}, so it is no role directory"
        )
    variables = staged / ROLE_FILE_VARS_MAIN
    try:
        data = load_yaml_tagged(variables) if variables.is_file() else None
    except (ValueError, YAMLError) as exc:
        raise CustomRoleError(
            f"{group}: {ROLE_FILE_VARS_MAIN} cannot be read: {exc}"
        ) from exc
    application_id = data.get("application_id") if isinstance(data, dict) else None
    if application_id != group:
        raise CustomRoleError(
            f"{group}: {ROLE_FILE_VARS_MAIN} application_id is {application_id!r}, but the group is '{group}'; core never renames a role"
        )


@contextlib.contextmanager
def _locked(work_dir: Path) -> Iterator[None]:
    work_dir.mkdir(parents=True, exist_ok=True)
    lock = work_dir / LOCK_FILE
    descriptor = os.open(lock, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(
                f"[INFO] waiting for another custom-role pull or clean of this checkout ({lock})",
                file=sys.stderr,
                flush=True,
            )
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        _discard([entry for entry in work_dir.iterdir() if entry.name != LOCK_FILE])
        yield
    finally:
        os.close(descriptor)


def _holder(work_dir: Path, prefix: str, holders: list[Path]) -> Path:
    holder = Path(tempfile.mkdtemp(prefix=f"{prefix}.", dir=work_dir))
    holders.append(holder)
    return holder


def _retired(entry: Path, work_dir: Path, holders: list[Path]) -> Path:
    return _holder(work_dir, f"{entry.name}.retired", holders) / entry.name


def _rename_all(moves: list[tuple[Path, Path]]) -> None:
    done: list[tuple[Path, Path]] = []
    try:
        for old, new in moves:
            old.rename(new)
            done.append((old, new))
    except BaseException:
        for old, new in reversed(done):
            new.rename(old)
        raise


def _discard(entries: list[Path]) -> None:
    for entry in entries:
        try:
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        except OSError as exc:
            print(
                f"[WARN] cannot remove {entry} ({exc}); container-owned leftovers "
                "go with make clean-container-owned",
                file=sys.stderr,
            )
