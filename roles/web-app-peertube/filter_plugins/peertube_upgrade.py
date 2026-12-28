from __future__ import annotations

import re
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from ansible.errors import AnsibleFilterError

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.digests import COMMIT
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-peertube"

_UNDECLARED = "undeclared"
_INCOMPLETE = "incomplete"
_NO_DATABASE = ". If this instance never had a database, delete peertube.release"

LAST_MIGRATION_VERSIONS: dict[str, int] = {
    "6.0.0": 800,
    "6.0.1": 800,
    "6.0.2": 800,
    "6.0.3": 800,
    "6.0.4": 800,
    "6.1.0": 835,
    "6.2.0": 860,
    "6.2.1": 860,
    "6.3.0": 865,
    "6.3.1": 865,
    "6.3.2": 865,
    "6.3.3": 865,
    "7.0.0": 865,
    "7.0.1": 865,
    "7.1.0": 875,
    "7.1.1": 875,
    "7.2.0": 895,
    "7.2.1": 895,
    "7.2.2": 895,
    "7.2.3": 895,
    "7.3.0": 925,
    "8.0.0": 970,
    "8.0.1": 970,
    "8.0.2": 970,
    "8.1.0": 1000,
    "8.1.1": 1000,
    "8.1.2": 1000,
    "8.1.3": 1000,
    "8.1.4": 1000,
    "8.1.5": 1000,
    "8.1.6": 1000,
    "8.1.7": 1000,
    "8.1.8": 1001,
    "8.2.0": 1040,
    "8.2.1": 1040,
    "8.2.2": 1040,
    "8.2.3": 1040,
    "8.2.4": 1040,
    "8.3.0": 1125,
    "8.3.1": 1130,
    "8.3.2": 1130,
    "9.0.0": 1210,
    "9.0.1": 1210,
}

_RELEASE_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.-]+)?$")
_SCRIPT_RE = re.compile(r"^peertube-(\d+)\.(\d+)(?:\.(\d+))?\.js$")


class _Record(NamedTuple):
    release: str
    image: str
    migration: int
    declared: bool
    complete: bool


def _key(release: str) -> tuple[int, ...]:
    return tuple(int(part) for part in release.split("."))


def peertube_release(version: Any) -> str:
    """Normalise an image tag or a recorded release.

    Args:
        version: ``v8.3.1``, ``v7.3.0-bookworm`` or ``8.3.1``.

    Returns:
        The release as ``X.Y.Z``.
    """
    match = _RELEASE_RE.match(str(version).strip())
    if match is None:
        raise AnsibleFilterError(
            f"peertube_release: {version!r} names no PeerTube release; "
            "pin services.peertube.version to an explicit vX.Y.Z tag"
        )
    return ".".join(match.groups())


def peertube_migration_version(release: Any) -> int:
    """Look up the schema version a release migrates its database to.

    Args:
        release: a release in any form ``peertube_release`` accepts.

    Returns:
        The ``LAST_MIGRATION_VERSION`` of that release.
    """
    normalised = peertube_release(release)
    if normalised not in LAST_MIGRATION_VERSIONS:
        raise AnsibleFilterError(
            f"peertube_migration_version: release {normalised} is missing from "
            "LAST_MIGRATION_VERSIONS in roles/web-app-peertube/filter_plugins/"
            "peertube_upgrade.py; add its LAST_MIGRATION_VERSION from "
            "server/core/initializers/constants.ts"
        )
    return LAST_MIGRATION_VERSIONS[normalised]


def _release_for_migration(migration: int, ceiling: str) -> str:
    candidates = [
        release
        for release, last in LAST_MIGRATION_VERSIONS.items()
        if last <= migration and _key(release) <= _key(ceiling)
    ]
    if not candidates:
        oldest = min(LAST_MIGRATION_VERSIONS, key=_key)
        raise AnsibleFilterError(
            f"PeerTube data at migration {migration} predates release {oldest}, "
            "the oldest release the role can place; upgrade it by hand first"
        )
    return max(candidates, key=_key)


def _is_upstream(service: dict[str, Any]) -> bool:
    upstream = load_yaml(ROLE_DIR / ROLE_FILE_META_SERVICES)["peertube"]["image"]
    return not service["custom"] and f"/{service['image']}".endswith(f"/{upstream}")


def _read_record(marker: Any) -> _Record:
    lines = str(marker).split()
    return _Record(
        release=peertube_release(lines[0]) if lines else "",
        image=lines[1] if len(lines) > 1 else "",
        migration=int(lines[2]) if len(lines) > 2 else 0,
        declared=_UNDECLARED not in lines[3:],
        complete=_INCOMPLETE not in lines[3:],
    )


def _write_record(record: _Record) -> str:
    if not record.image:
        return record.release
    notes = [
        *([] if record.declared else [_UNDECLARED]),
        *([] if record.complete else [_INCOMPLETE]),
    ]
    return "\n".join([record.release, record.image, str(record.migration), *notes])


def peertube_pin(service: dict[str, Any]) -> dict[str, Any]:
    """Describe the image a deploy rolls out.

    Args:
        service: the merged ``services.peertube`` entry.

    Returns:
        ``release``: the upstream release the image is, or is based on.
        ``image``: the commit of a build, the reference of another image,
        ``""`` for the upstream image.
        ``migration``: the migration the image leaves its database at.
        ``declared``: whether the inventory names the last migration of a fork.
        ``marker``: what the host records once the image took over the data:
        the release, and for any other image than upstream its ``image``, its
        ``migration`` and whether that number is undeclared, a line each.
    """
    release = peertube_release(service["version"])
    declared = service["fork"]["migration_version"]
    migration = int(declared or peertube_migration_version(release))
    if _is_upstream(service):
        image = ""
    elif service["custom"]:
        image = service["fork"]["commit"]
    else:
        image = f"{service['image']}:{service['version']}"
    return {
        "release": release,
        "image": image,
        "migration": migration,
        "declared": bool(declared),
        "marker": _write_record(
            _Record(release, image, migration, bool(declared), complete=True)
        ),
    }


def peertube_reached_record(pin: dict[str, Any], data: str, migration: Any) -> str:
    """Record the migration a server reached beyond the one its image names.

    Args:
        pin: the ``peertube_pin`` of the image this deploy rolls out.
        data: the ``data`` of the ``peertube_upgrade_plan``.
        migration: ``application.migrationVersion`` read after the start.

    Returns:
        What the host records until a deploy of that data completes.
    """
    return _write_record(
        _Record(
            data or pin["release"],
            pin["image"],
            int(migration),
            declared=True,
            complete=False,
        )
    )


def _carries_fork_migrations(record: _Record, migration: Any) -> bool:
    if not record.image:
        return False
    if migration is None:
        return record.declared
    if not str(migration).strip():
        return False
    number = int(migration)
    if not record.declared:
        return number > record.migration
    return (
        number >= record.migration
        or number > peertube_migration_version(record.release)
        or number not in LAST_MIGRATION_VERSIONS.values()
    )


def _is_repository_address(address: str) -> bool:
    try:
        parts = urlsplit(address)
    except ValueError:
        return False
    if "@" in address or parts.query or parts.fragment:
        return False
    if parts.scheme == "file":
        return not parts.netloc and parts.path.startswith("/")
    return parts.scheme == "https" and bool(parts.hostname)


def _whitespace_problems(service: dict[str, Any], fork: dict[str, str]) -> list[str]:
    values = {
        "image": str(service["image"]),
        "version": str(service["version"]),
        **{f"fork.{key}": value for key, value in fork.items()},
    }
    return [
        f"services.peertube.{key} must not contain whitespace"
        for key, value in values.items()
        if re.search(r"\s", value)
    ]


def _checkout_problems(checkout: dict[str, Any], fork: dict[str, str]) -> list[str]:
    return [
        f"services.stack.checkout.{key} and services.peertube.{alias} follow "
        f"services.peertube.fork.{source}; set only that key"
        for key, alias, source in (
            ("url", "repository", "repository"),
            ("ref", "ref", "commit"),
        )
        if str(checkout[key]) != fork[source]
    ]


def _build_problems(fork: dict[str, str]) -> list[str]:
    problems = []
    if not _is_repository_address(fork["repository"]):
        problems.append(
            "services.peertube.fork.repository must be an https:// address "
            "without credentials, or file:// with an absolute path on the "
            "stack host, and contain no @"
        )
    if COMMIT.fullmatch(fork["commit"]) is None:
        problems.append(
            "services.peertube.fork.commit must be a full lowercase "
            "40-character commit id, not a branch, a tag or a short id"
        )
    return problems


def _source_problems(custom: Any, fork: dict[str, str]) -> list[str]:
    if not isinstance(custom, bool):
        return ["services.peertube.custom must be true or false"]
    if custom:
        return _build_problems(fork)
    return [
        f"services.peertube.fork.{key} is set, but services.peertube.custom "
        "is false, so nothing would be built from it"
        for key in ("repository", "commit")
        if fork[key]
    ]


def _migration_problems(service: dict[str, Any], migration: str) -> list[str]:
    try:
        last = peertube_migration_version(service["version"])
    except AnsibleFilterError as exc:
        return [str(exc)]
    if migration and _is_upstream(service):
        problem = (
            "services.peertube.fork.migration_version is set, but "
            "services.peertube.image is the upstream image"
        )
    elif migration and not (migration.isdecimal() and int(migration) >= last):
        problem = (
            "services.peertube.fork.migration_version must be a number of at "
            f"least {last}, the last migration of the release that "
            "services.peertube.version names"
        )
    else:
        return []
    return [problem]


def peertube_fork_problems(
    service: dict[str, Any], checkout: dict[str, Any]
) -> list[str]:
    """Find what keeps the configured image from being deployed.

    Args:
        service: the merged ``services.peertube`` entry.
        checkout: the merged ``services.stack.checkout`` entry, which the
            stack host clones.

    Returns:
        One message per problem, each naming the key to change. No message
        repeats the address, which may carry credentials.
    """
    fork = {key: str(value) for key, value in service["fork"].items()}
    return [
        *_whitespace_problems(service, fork),
        *_checkout_problems(checkout, fork),
        *_source_problems(service["custom"], fork),
        *_migration_problems(service, fork["migration_version"]),
    ]


def _refuse_lossy_deploy(pin: dict[str, Any], record: _Record, migration: Any) -> None:
    if record.release and _key(record.release) > _key(pin["release"]):
        raise AnsibleFilterError(
            f"PeerTube data was deployed with release {record.release}, newer "
            f"than the pinned release {pin['release']}; refusing to downgrade"
        )
    if _carries_fork_migrations(record, migration) and not pin["declared"]:
        raise AnsibleFilterError(
            "PeerTube data carries the migrations of a fork, and the inventory "
            "declares none in services.peertube.fork.migration_version; the "
            "server would skip its own migrations below them. Declare the last "
            "migration of the fork to deploy its image, or restore a backup "
            "from before the fork"
            f"{'' if record.complete or migration is not None else _NO_DATABASE}"
        )


def _refuse_unknown_migration(
    pin: dict[str, Any], record: _Record, migration: Any
) -> None:
    unfinished_fork = not record.declared and not record.complete
    if (
        migration is None
        and unfinished_fork
        and record.image != pin["image"]
        and not pin["declared"]
    ):
        raise AnsibleFilterError(
            "The last deploy from or to a fork did not finish, and the database "
            "cannot be read to look up the migration it reached. Start the "
            "database and deploy again, deploy the image of that fork again, or "
            "declare its last migration in services.peertube.fork.migration_version"
            f"{_NO_DATABASE}"
        )


def _release_of_data(pin: dict[str, Any], record: _Record, migration: Any) -> str:
    if migration is None:
        return record.release
    if not str(migration).strip():
        return ""
    data_migration = int(migration)
    if data_migration > pin["migration"]:
        raise AnsibleFilterError(
            f"PeerTube data is at migration {data_migration}, newer than "
            f"migration {pin['migration']} of the pinned release "
            f"{pin['release']}; refusing to downgrade. An image of a fork "
            "with migrations of its own names the last one in "
            "services.peertube.fork.migration_version"
        )
    known = [_release_for_migration(data_migration, pin["release"])]
    if record.release:
        known.append(record.release)
    return min(known, key=_key)


def _started_marker(
    pin: dict[str, Any], record: _Record, data: str, stale: bool
) -> str:
    if pin["image"] and stale:
        return _write_record(
            _Record(
                data or pin["release"],
                pin["image"],
                pin["migration"],
                pin["declared"],
                complete=False,
            )
        )
    if data and _key(data) < _key(pin["release"]):
        return data
    if record.image and stale:
        return _write_record(record._replace(complete=False))
    return ""


def peertube_upgrade_plan(
    pin: dict[str, Any], marker: Any, migration: Any
) -> dict[str, Any]:
    """Decide what a deploy of ``pin`` has to do to the existing data.

    Args:
        pin: the ``peertube_pin`` of the image this deploy rolls out.
        marker: what this host recorded before the pinned image started,
            ``""`` when it recorded nothing.
        migration: ``application.migrationVersion`` read before the pinned
            image started, ``""`` when the database holds no PeerTube data,
            ``None`` when the database could not be read.

    Returns:
        ``pinned``: the pinned release.
        ``data``: the oldest release the existing data may still be on,
        ``""`` when there is no data.
        ``upgrade``: whether ``data`` is older than ``pinned``.
        ``migrate``: whether the server may migrate ``data`` on its start.
        ``replace_assets``: whether the image-seeded client assets may come
        from another image than the pinned one.
        ``marker``: what the host records from before the start until the
        deploy completes, ``""`` when the present record stays.
    """
    pinned = pin["release"]
    record = _read_record(marker)
    _refuse_lossy_deploy(pin, record, migration)
    _refuse_unknown_migration(pin, record, migration)
    data = _release_of_data(pin, record, migration)

    replaces_image = record.image != pin["image"] or not record.complete
    stale = replaces_image or record.release != pinned or data not in ("", pinned)
    upgrade = bool(data) and _key(data) < _key(pinned)
    return {
        "pinned": pinned,
        "data": data,
        "upgrade": upgrade,
        "migrate": upgrade or (bool(data) and replaces_image),
        "replace_assets": bool(record.release or data) and stale,
        "marker": _started_marker(pin, record, data, stale),
    }


def peertube_migration_scripts(filenames: Any, data: Any, pinned: Any) -> list[str]:
    """Pick the manual migration scripts an upgrade has to run.

    Args:
        filenames: the entries of ``dist/scripts/migrations`` in the pinned
            image.
        data: the release the existing data is on.
        pinned: the release this deploy rolls out.

    Returns:
        The ``peertube-X.Y.js`` names above ``data`` up to ``pinned``,
        oldest first.
    """
    lower = _key(peertube_release(data))
    upper = _key(peertube_release(pinned))
    selected: list[tuple[tuple[int, ...], str]] = []
    for name in filenames:
        match = _SCRIPT_RE.match(str(name).strip())
        if match is None:
            continue
        release = tuple(int(part or 0) for part in match.groups())
        if lower < release <= upper:
            selected.append((release, str(name).strip()))
    return [name for _, name in sorted(selected)]


class FilterModule:
    def filters(self):
        return {
            "peertube_pin": peertube_pin,
            "peertube_reached_record": peertube_reached_record,
            "peertube_fork_problems": peertube_fork_problems,
            "peertube_upgrade_plan": peertube_upgrade_plan,
            "peertube_migration_scripts": peertube_migration_scripts,
        }
