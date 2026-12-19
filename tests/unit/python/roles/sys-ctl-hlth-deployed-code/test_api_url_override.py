import tempfile
import unittest
import uuid
from pathlib import Path

from jinja2.nativetypes import NativeEnvironment

from plugins.lookup.config import LookupModule
from utils import PROJECT_ROOT
from utils.cache import base as cache_base
from utils.cache.yaml import dump_yaml_str, load_yaml
from utils.roles.mapping import (
    ROLE_FILE_DEFAULTS_MAIN,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)

ROLE = "sys-ctl-hlth-deployed-code"
ROLE_DIR = PROJECT_ROOT / "roles" / ROLE
PROVIDERS_PATH = "services.deployed-code.providers"
PATH = f"{PROVIDERS_PATH}.github.api_url"
DEFAULT = "https://api.github.test"  # nocheck: url
OVERRIDE = "https://ghe.example.org/api/v3"  # nocheck: url


class TestDeployedCodeApiUrl(unittest.TestCase):
    def setUp(self):
        cache_base._reset()
        self.addCleanup(cache_base._reset)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        services = self.root / "roles" / ROLE / ROLE_FILE_META_SERVICES
        services.parent.mkdir(parents=True)
        services.write_text(
            dump_yaml_str(
                {"deployed-code": {"providers": {"github": {"api_url": DEFAULT}}}}
            ),
            encoding="utf-8",
        )
        self.tokens = self.root / "tokens.yml"
        self.tokens.write_text("{}\n", encoding="utf-8")

    def resolve(self, variables):
        return LookupModule().run(
            [ROLE, PATH],
            variables={**variables, "FILE_TOKENS": str(self.tokens)},
            roles_dir=str(self.root / "roles"),
        )[0]

    def test_role_default_applies_without_inventory(self):
        self.assertEqual(self.resolve({}), DEFAULT)

    def test_inventory_override_wins(self):
        variables = {
            "applications": {
                ROLE: {
                    "services": {
                        "deployed-code": {
                            "providers": {"github": {"api_url": OVERRIDE}}
                        }
                    }
                }
            }
        }
        self.assertEqual(self.resolve(variables), OVERRIDE)

    def test_the_check_reads_the_url_only_through_the_config_lookup(self):
        role_vars = load_yaml(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))
        names = role_vars["HLTH_DEPLOYED_CODE_CONFIG"]["providers"]
        resolved = {name: {"api_url": uuid.uuid4().hex} for name in names}

        def lookup(kind, role, path):
            if (kind, role, path) != ("config", ROLE, PROVIDERS_PATH):
                raise AssertionError(f"unexpected lookup {kind} {role} {path}")
            return resolved

        env = NativeEnvironment()
        env.globals["lookup"] = lookup
        providers = env.from_string(role_vars["HLTH_DEPLOYED_CODE_PROVIDERS"]).render()
        for name, settings in names.items():
            with self.subTest(provider=name):
                self.assertEqual(
                    env.from_string(settings["api_url"]).render(
                        HLTH_DEPLOYED_CODE_PROVIDERS=providers
                    ),
                    resolved[name]["api_url"],
                )
        self.assertFalse((ROLE_DIR / ROLE_FILE_DEFAULTS_MAIN).exists())


if __name__ == "__main__":
    unittest.main()
