from __future__ import annotations

import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from ansible.plugins.filter.mathstuff import FilterModule as MathFilters
from jinja2.nativetypes import NativeEnvironment

from plugins.filter.libretranslate_store import FilterModule as StoreFilters
from plugins.filter.litellm.ai_models import STORE_ROLE, ai_models, ai_models_for_host
from plugins.filter.litellm.ai_models import FilterModule as ModelFilters
from plugins.lookup.cache_artefacts import LookupModule as CacheArtefacts
from utils import PROJECT_ROOT
from utils.cache.artefacts import records
from utils.cache.yaml import load_yaml
from utils.models.schema import read
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / STORE_ROLE


def _environment() -> NativeEnvironment:
    environment = NativeEnvironment()
    for module in (CoreFilters, MathFilters, StoreFilters, ModelFilters):
        environment.filters.update(module().filters())

    def lookup(kind: str, *terms: str, base: str = ""):
        if kind == "config":
            return read(ROLE)
        return CacheArtefacts().run(list(terms), base=base)[0]

    environment.globals["lookup"] = lookup
    return environment


def _local_models(arch: str) -> list[dict]:
    artefacts = records("")
    picked = ai_models_for_host(
        read(ROLE), arch, 8192, mem_limit="4g", artefacts=artefacts
    )
    return ai_models(picked, artefacts, purpose="chat")


def _seeded(local_models: list[dict]) -> set[str]:
    """
    Args:
        local_models: the ``AI_LOCAL_MODELS`` of the host.

    Returns:
        The names of the store role's own artefacts its seed fetches.
    """
    variables = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
    environment = _environment()
    context = {
        "AI_LOCAL_MODELS": local_models,
        "MODELS_DEPLOYED_ROLES": [STORE_ROLE],
        "MODELS_ARTEFACT_BASE": "",
    }
    unpicked = environment.from_string(variables["MODELS_UNPICKED"]).render(**context)
    seeded = environment.from_string(variables["MODELS_ARTEFACTS"]).render(
        MODELS_UNPICKED=unpicked, **context
    )
    return {record["name"] for record in seeded}


def _candidates() -> set[str]:
    return {
        entry["artefact"] for entry in ai_models(read(ROLE), records(""), purpose="chat")
    }


class TestUnpickedNotSeeded(unittest.TestCase):
    def test_the_store_seeds_only_the_local_models_the_host_picked(self) -> None:
        for arch in ("amd64", "arm64"):
            with self.subTest(arch=arch):
                local = _local_models(arch)
                self.assertEqual(
                    _seeded(local) & _candidates(),
                    {entry["artefact"] for entry in local},
                )

    def test_negative_control_one_host_leaves_a_declared_model_unseeded(self) -> None:
        self.assertTrue(_candidates() - _seeded(_local_models("amd64")))

    def test_every_candidate_is_seeded_once_the_host_picks_them_all(self) -> None:
        everything = ai_models(read(ROLE), records(""), purpose="chat")
        self.assertEqual(_seeded(everything) & _candidates(), _candidates())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
