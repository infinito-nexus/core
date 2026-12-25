# covers: roles/svc-bkp-volume-2-local/lookup_plugins/backup_stop_applications.py
import importlib
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

STOPS = importlib.import_module(
    "roles.svc-bkp-volume-2-local.lookup_plugins.backup_stop_applications"
)
role_files = importlib.import_module(
    "roles.svc-bkp-volume-2-local.tests.lint.python.test_maintenance"
).role_files


def switch_readers(roles_dir, files):
    """
    Args:
        roles_dir: the roles tree the files belong to.
        files: the files of that tree to scan.

    Returns:
        Every file that can leave out a container and reads the switch of a
        service of its role that a backup stops.
    """
    readers = []
    for path in files:
        role, *rest = path.relative_to(roles_dir).parts
        decides = rest[:1] == ["tasks"] or "/".join(rest) == ROLE_FILE_VARS_MAIN
        if not decides and not path.match("templates/compose*.j2"):
            continue
        services_file = roles_dir / role / ROLE_FILE_META_SERVICES
        if not services_file.is_file():
            continue
        services = load_yaml_any(str(services_file)) or {}
        if any(
            f"services.{key}.enabled" in read_text(str(path))
            for key, service in services.items()
            if STOPS._stops_for_backup(service)
        ):
            readers.append(path)
    return sorted(readers)


class TestSwitchDecidesNoContainer(unittest.TestCase):
    def test_no_role_leaves_out_a_stopped_container_by_its_switch(self):
        roles = PROJECT_ROOT / "roles"
        self.assertEqual(
            switch_readers(roles, role_files()),
            [],
            "backup_stop_applications ignores this switch, so it names a role "
            "that runs no such container. Read the switch there first.",
        )

    def test_negative_control_a_role_that_renders_by_the_switch_is_found(self):
        switch = "{% if lookup('config', application_id, 'services.shop.enabled') %}"
        with tempfile.TemporaryDirectory() as scratch:
            role = Path(scratch) / "web-app-shop"
            meta = role / ROLE_FILE_META_SERVICES
            meta.parent.mkdir(parents=True)
            compose = role / ROLE_FILE_TEMPL_COMPOSE
            compose.parent.mkdir(parents=True)
            compose.write_text(switch, encoding="utf-8")
            for stop_required, found in (("true", [compose]), ("false", [])):
                with self.subTest(stop_required=stop_required):
                    meta.write_text(
                        "shop:\n  image: shop\n  backup:\n"
                        f"    stop_required: {stop_required}\n",
                        encoding="utf-8",
                    )
                    self.assertEqual(
                        switch_readers(Path(scratch), [meta, compose]), found
                    )


if __name__ == "__main__":
    unittest.main()
