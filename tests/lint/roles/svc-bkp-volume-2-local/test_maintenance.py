import importlib
import os
import re
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.mounts import (
    mount_default_read_only,
    normalize_volumes_meta,
)
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_TEMPL_COMPOSE,
)

_unit = importlib.import_module(
    "tests.unit.python.roles.svc-bkp-volume-2-local.test_maintenance"
)
SIGNAL_OWNERS = _unit.SIGNAL_OWNERS
signal_references = _unit.signal_references
switched_off = importlib.import_module(
    "roles.svc-bkp-volume-2-local.lookup_plugins.backup_stop_applications"
)._switched_off
SIGNAL_SOURCE = re.compile(
    r"^(?:/run/infinito/maintenance|\{\{\s*DIR_MAINTENANCE\s*\}\})(?:/|$)"
)
SIGNAL_MOUNT = re.compile(
    r"(?<![^\s'\"])(?:/run/infinito/maintenance|\{\{\s*DIR_MAINTENANCE\s*\}\})"
    r"(?:/[^\s:'\"]*)?"
    r":(?:\{\{[^}]*\}\}|[^\s:'\"{])+(?::(?P<options>[\w,]+))?(?=[\s'\"]|$)",
    re.MULTILINE,
)


def writable_short_mount(text):
    """
    Args:
        text: a file's content.

    Returns:
        Whether a ``source:target[:options]`` mount of the signal lacks ``ro``.
    """
    return any(
        "ro" not in (match["options"] or "").split(",")
        for match in SIGNAL_MOUNT.finditer(text)
    )


def read_only_of(declaration, inherited):
    """
    Args:
        declaration: a volume entry or one of its mounts.
        inherited: the read-only policy that applies when it sets none.

    Returns:
        The declaration's own read_only, else the inherited policy.
    """
    if "read_only" in declaration:
        return declaration["read_only"]
    return inherited


def bind_writable(entry):
    """
    Args:
        entry: a canonical bind entry of meta/volumes.yml.

    Returns:
        Whether one of its mounts ends up without read_only.
    """
    policy = read_only_of(entry, mount_default_read_only(entry))
    mounts = [m for m in entry.get("mounts") or [] if isinstance(m, dict)]
    return any(not read_only_of(mount, policy) for mount in mounts)


def writable_canonical_mount(volumes_file):
    """
    Args:
        volumes_file: a role's meta/volumes.yml, absent when the role has none.

    Returns:
        Whether a bind of the signal reaches a service without read_only.
    """
    if not volumes_file.is_file():
        return False
    entries = normalize_volumes_meta(load_yaml_any(str(volumes_file)))
    return any(
        bind_writable(entry)
        for entry in entries.values()
        if entry.get("type") == "bind" and SIGNAL_SOURCE.match(str(entry["source"]))
    )


def role_files():
    """Returns:
    Every file of the project's roles tree.
    """
    roles = f"{PROJECT_ROOT / 'roles'}{os.sep}"
    return [Path(path) for path in iter_project_files() if path.startswith(roles)]


def maintenance_consumers(roles_dir):
    """
    Args:
        roles_dir: the roles tree to read.

    Returns:
        The roles whose meta/services.yml sets ``maintenance.enabled`` to
        anything but false, the readers the backup role mounts the signal into.
    """
    consumers = set()
    for services_file in sorted(roles_dir.glob(f"*/{ROLE_FILE_META_SERVICES}")):
        services = load_yaml_any(str(services_file)) or {}
        entry = services.get("maintenance") if isinstance(services, dict) else None
        if (
            isinstance(entry, dict)
            and entry.get("enabled") is not None
            and not switched_off(entry.get("enabled"))
        ):
            consumers.add(services_file.parent.parent.name)
    return consumers


def writable_signal_mounts(roles_dir, consumers, files):
    """
    Args:
        roles_dir: the roles tree the files belong to.
        consumers: roles that may read the signal.
        files: the files of that tree to scan.

    Returns:
        Every file of a consumer that mounts the maintenance directory
        without ``ro``: a short mount string or a canonical volumes.yml bind.
    """
    leaks = [
        path
        for path in signal_references(roles_dir, SIGNAL_OWNERS, files)
        if path.relative_to(roles_dir).parts[0] in consumers
        and writable_short_mount(read_text(str(path)))
    ]
    volumes = [roles_dir / role / ROLE_FILE_META_VOLUMES for role in consumers]
    return leaks + [
        path
        for path in volumes
        if path in files and path not in leaks and writable_canonical_mount(path)
    ]


def signal_leaks(roles_dir, files):
    """
    Args:
        roles_dir: the roles tree to read.
        files: the files of that tree to scan.

    Returns:
        Every vhost or non-reader file naming the signal, and every writable
        mount of it in a reader.
    """
    consumers = maintenance_consumers(roles_dir)
    leaks = signal_references(roles_dir, SIGNAL_OWNERS | consumers, files)
    return sorted(leaks + writable_signal_mounts(roles_dir, consumers, files))


class TestConsumers(unittest.TestCase):
    def test_no_vhost_serves_the_signal(self):
        roles = PROJECT_ROOT / "roles"
        self.assertEqual(signal_leaks(roles, role_files()), [])

    def test_negative_control_a_reader_mounting_the_signal_writable_is_caught(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            meta = root / "web-app-reader" / ROLE_FILE_META_SERVICES
            meta.parent.mkdir(parents=True)
            meta.write_text("maintenance:\n  enabled: true\n", encoding="utf-8")
            off = root / "web-app-off" / ROLE_FILE_META_SERVICES
            off.parent.mkdir(parents=True)
            off.write_text("maintenance:\n  enabled: 'off'\n", encoding="utf-8")
            templates = root / "web-app-reader" / "templates"
            templates.mkdir(parents=True)
            read_only = "{{ DIR_MAINTENANCE }}:{{ DIR_MAINTENANCE }}:ro"
            off_ref = root / "web-app-off" / ROLE_FILE_TEMPL_COMPOSE
            off_ref.parent.mkdir(parents=True)
            off_ref.write_text(f"- {read_only}\n", encoding="utf-8")
            for index, (mount, caught) in enumerate(
                (
                    (read_only, False),
                    ("{{ DIR_MAINTENANCE }}:/signal:ro,z", False),
                    ("/run/infinito/maintenance-backup:/backup", False),
                    ("/run/infinito/maintenance:/run/infinito/maintenance", True),
                    ("{{ DIR_MAINTENANCE }}:/signal:rw", True),
                    ("{{ DIR_MAINTENANCE }}:/signal:rw,z", True),
                    ("{{ DIR_MAINTENANCE }}:/signal:z", True),
                )
            ):
                with self.subTest(mount=mount):
                    compose = templates / f"compose-{index}.yml.j2"
                    compose.write_text(f"volumes:\n  - {mount}\n", encoding="utf-8")
                    leaks = [compose, off_ref] if caught else [off_ref]
                    files = [meta, off, compose, off_ref]
                    self.assertEqual(signal_leaks(root, files), sorted(leaks))

    def test_negative_control_a_writable_canonical_bind_is_caught(self):
        bind = "signal:\n  type: bind\n  source: '{{ DIR_MAINTENANCE }}'\n"
        mount = "  mounts:\n    - service: app\n      target: /signal\n"
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            meta = root / "web-app-reader" / ROLE_FILE_META_SERVICES
            meta.parent.mkdir(parents=True)
            meta.write_text("maintenance:\n  enabled: true\n", encoding="utf-8")
            volumes = root / "web-app-reader" / ROLE_FILE_META_VOLUMES
            for read_only, caught in (("true", False), ("false", True)):
                with self.subTest(read_only=read_only):
                    volumes.write_text(
                        f"{bind}  read_only: {read_only}\n{mount}", encoding="utf-8"
                    )
                    leaks = [volumes] if caught else []
                    self.assertEqual(signal_leaks(root, [meta, volumes]), leaks)


if __name__ == "__main__":
    unittest.main()
