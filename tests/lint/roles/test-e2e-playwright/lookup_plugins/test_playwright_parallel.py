import importlib.util
import sys
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_TESTS, ROLE_FILE_META_VARIANTS


def _load_module():
    path = (
        PROJECT_ROOT
        / "roles"
        / "test-e2e-playwright"
        / "lookup_plugins"
        / "playwright_parallel.py"
    )
    spec = importlib.util.spec_from_file_location("playwright_parallel_lookup", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["playwright_parallel_lookup"] = module
    spec.loader.exec_module(module)
    return module


_plugin = _load_module()


def declared_caps() -> dict:
    """Collect every role's ``playwright.parallel`` entry.

    Returns:
        The declared value per role name, for the roles that declare one.
    """
    found = {}
    for role in sorted(
        path for path in (PROJECT_ROOT / "roles").iterdir() if path.is_dir()
    ):
        playwright = (
            load_yaml_any(str(role / ROLE_FILE_META_TESTS), default_if_missing={}) or {}
        ).get("playwright") or {}
        if "parallel" in playwright:
            found[role.name] = playwright["parallel"]
    return found


class TestPlaywrightParallelLookup(unittest.TestCase):
    def test_every_declared_cap_list_is_valid_and_covers_every_variant(self):
        for role, caps in declared_caps().items():
            with self.subTest(role=role):
                _plugin.validate_caps(role, caps)
                variants = load_yaml_any(
                    str(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_VARIANTS),
                    default_if_missing=[{}],
                )
                self.assertEqual(len(caps), len(variants))


if __name__ == "__main__":
    unittest.main()
