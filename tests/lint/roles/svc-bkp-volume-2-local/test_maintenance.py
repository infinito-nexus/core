import importlib
import os
import re
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

_unit = importlib.import_module(
    "tests.unit.python.roles.svc-bkp-volume-2-local.test_maintenance"
)
SIGNAL_OWNERS = _unit.SIGNAL_OWNERS
signal_references = _unit.signal_references
WRITABLE_MOUNT = re.compile(
    r"(?<![^\s'\"])(?:/run/infinito/maintenance|\{\{\s*DIR_MAINTENANCE\s*\}\})"
    r"[^\s:'\"]*"
    r":(?:\{\{[^}]*\}\}|[^\s:'\"{])+(?::rw)?(?=[\s'\"]|$)",
    re.MULTILINE,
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
        if isinstance(entry, dict) and entry.get("enabled") not in (None, False):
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
        without ``:ro``.
    """
    return [
        path
        for path in signal_references(roles_dir, SIGNAL_OWNERS, files)
        if path.relative_to(roles_dir).parts[0] in consumers
        and WRITABLE_MOUNT.search(read_text(str(path)))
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
            off.write_text("maintenance:\n  enabled: false\n", encoding="utf-8")
            templates = root / "web-app-reader" / "templates"
            templates.mkdir(parents=True)
            read_only = "{{ DIR_MAINTENANCE }}:{{ DIR_MAINTENANCE }}:ro"
            off_ref = root / "web-app-off" / ROLE_FILE_TEMPL_COMPOSE
            off_ref.parent.mkdir(parents=True)
            off_ref.write_text(f"- {read_only}\n", encoding="utf-8")
            for index, (mount, caught) in enumerate(
                (
                    (read_only, False),
                    ("/run/infinito/maintenance:/run/infinito/maintenance", True),
                    ("{{ DIR_MAINTENANCE }}:/signal:rw", True),
                )
            ):
                with self.subTest(mount=mount):
                    compose = templates / f"compose-{index}.yml.j2"
                    compose.write_text(f"volumes:\n  - {mount}\n", encoding="utf-8")
                    leaks = [compose, off_ref] if caught else [off_ref]
                    files = [meta, off, compose, off_ref]
                    self.assertEqual(signal_leaks(root, files), sorted(leaks))


if __name__ == "__main__":
    unittest.main()
