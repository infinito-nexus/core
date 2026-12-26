# covers: roles/web-svc-translate/** tests/unit/*/roles/web-svc-translate/** utils/** group_vars/** plugins/** roles/**
from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
ROLE = "web-svc-translate"
ENGINES = {
    "TRANSLATE_LIBRETRANSLATE_URL": (
        "svc-ai-libretranslate-engine",
        "libretranslate-engine",
    ),
    "TRANSLATE_LTENGINE_URL": ("svc-ai-ltengine", "ltengine"),
    "TRANSLATE_NLLB_URL": ("svc-ai-nllb-engine", "nllb-engine"),
    "TRANSLATE_WEBLATE_URL": ("web-app-weblate", "weblate"),
}


class TestEngineAddresses(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        lookup_loader.add_directory(str(PROJECT_ROOT / "plugins/lookup"))
        filter_loader.add_directory(str(PROJECT_ROOT / "plugins/filter"))
        cls.declared = load_yaml(str(ROLES / ROLE / ROLE_FILE_VARS_MAIN))

    def _address(self, name: str, mode: str) -> str:
        templar = Templar(
            loader=DataLoader(),
            variables={
                "DEPLOYMENT_MODE": mode,
                "application_id": ROLE,
                "applications": {},
            },
        )
        return templar.template(trust_as_template(self.declared[name]))

    def test_every_engine_is_reached_where_its_role_runs_it(self) -> None:
        for name, (role, key) in ENGINES.items():
            engine = load_yaml(str(ROLES / role / ROLE_FILE_META_SERVICES))[key]
            port = engine["ports"]["internal"]["http"]
            for mode, host in (
                (COMPOSE, engine["name"]),
                (SWARM, engine["name"]),
                (KUBERNETES, f"{key}.{role}.svc"),
            ):
                with self.subTest(name, mode=mode):
                    self.assertEqual(self._address(name, mode), f"http://{host}:{port}")


if __name__ == "__main__":
    unittest.main()
