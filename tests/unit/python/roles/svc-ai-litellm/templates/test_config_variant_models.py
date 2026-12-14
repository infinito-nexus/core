from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.filter.litellm.ai_models import ai_models
from utils.cache.variants import get_variants
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT
from .test_config_model_list import MANIFEST, render, routes

ROLE = "svc-ai-litellm"
TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks" / "00_core.yml"
GUARD = "🛑 Refuse the retired services.litellm.remote_models list"
EVERY_KEY = {"openai": "sk-a", "anthropic": "sk-b", "openrouter": "sk-c"}


def _guard_fires(inventory_value) -> bool:
    [task] = [task for task in load_yaml_any(TASKS) if task.get("name") == GUARD]

    def lookup(kind, role, path, default):
        if (kind, role, path) != ("config", ROLE, "services.litellm.remote_models"):
            raise AssertionError(f"unexpected lookup {kind} {role} {path}")
        return default if inventory_value is None else inventory_value

    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    rendered = env.from_string("{{ " + task["when"] + " }}").render(
        lookup=lookup, application_id=ROLE
    )
    return rendered == "True"


class TestVariantModels(unittest.TestCase):
    def test_every_variant_publishes_its_mocks_only_even_with_every_key(self) -> None:
        for index, variant in enumerate(get_variants()[ROLE]):
            declared = variant["models"]
            mocks = {
                entry["alias"]
                for entry in declared.values()
                if entry and entry.get("provider") == "mock"
            }
            with self.subTest(variant=index):
                published = routes(
                    render(
                        keys=EVERY_KEY, remote_models=ai_models(declared, kind="remote")
                    )
                )
                self.assertTrue(mocks)
                self.assertEqual(set(published), mocks)

    def test_the_default_publishes_every_shipped_remote_model_with_every_key(
        self,
    ) -> None:
        published = routes(
            render(keys=EVERY_KEY, remote_models=ai_models(MANIFEST, kind="remote"))
        )
        self.assertEqual(
            set(published), {entry["alias"] for entry in MANIFEST.values()}
        )


class TestRetiredRemoteModels(unittest.TestCase):
    def test_an_inventory_list_stops_the_deploy(self) -> None:
        self.assertTrue(_guard_fires([{"alias": "a", "provider": "openai"}]))
        self.assertTrue(_guard_fires([]))

    def test_without_the_list_the_deploy_goes_on(self) -> None:
        self.assertFalse(_guard_fires(None))


if __name__ == "__main__":
    unittest.main()
