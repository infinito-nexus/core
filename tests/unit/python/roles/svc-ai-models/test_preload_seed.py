# covers: roles/svc-ai-models/** tests/unit/*/roles/svc-ai-models/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import functools
import importlib
import unittest
import unittest.mock

from plugins.filter.litellm.local_model import declared_local_models
from plugins.lookup.cache_artefacts import LookupModule
from utils import PROJECT_ROOT
from utils.cache.artefacts import records
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml_str, load_yaml, load_yaml_any, load_yaml_str

gates = importlib.import_module(
    "tests.unit.python.roles.svc-ai-models.test_engine_gates"
)
route = importlib.import_module(
    "tests.unit.python.roles.svc-ai-models.test_nexus_route"
)

STORE_ROLE = "svc-ai-models"
SEED = ("role", STORE_ROLE, "utils/seed.yml")
CONSUMERS = {
    "svc-ai-ollama": "OLLAMA_PRELOAD_MODELS",
    "svc-ai-lmstudio": "LMSTUDIO_PRELOAD_MODELS",
}
REVISION = "e" * 40
ADDED = {
    "alias": "added:26b",
    "name": "added-26b-instruct",
    "url": f"https://huggingface.co/org/added-GGUF/resolve/{REVISION}/added.gguf",
    "revision": REVISION,
    "sha256": "d" * 64,
    "bytes": 1,
}
NAME_ONLY_SEED = (
    "{{ lookup('cache_artefacts', base=MODELS_ARTEFACT_BASE) | dict2items"
    " | selectattr('key', 'in', models_seeded | map(attribute='name') | list)"
    " | map(attribute='value') | list }}"
)


@functools.cache
def _records(base: str) -> dict[str, dict]:
    """
    Args:
        base: the artefact base the records are rewritten under.

    Returns:
        ``records(base)``, validated against the manifest contract once.
    """
    return records(base)


def _expression() -> str:
    [task] = load_yaml_any(
        str(PROJECT_ROOT / "roles" / STORE_ROLE / "tasks" / "utils" / "seed.yml")
    )
    return task["artefact_store"]["artefacts"]


def _core(role: str) -> str:
    return read_text(str(PROJECT_ROOT / "roles" / role / "tasks" / "00_core.yml"))


def _declared_preload() -> list[dict]:
    return declared_local_models(
        load_yaml(str(PROJECT_ROOT / "group_vars" / "all" / "16_ai.yml"))
    )


def _runs(task: dict, values: dict) -> bool:
    when = task.get("when", [])
    return all(
        gates.render("{{ " + condition + " }}", values, gates.no_lookup, native=True)
        for condition in (when if isinstance(when, list) else [when])
    )


def _unseeded(core: str, variable: str, expression: str, preload: list) -> list:
    """
    Args:
        core: the text of the consumer's ``tasks/00_core.yml``.
        variable: the preload variable the consumer's tasks read.
        expression: the ``artefacts`` expression of the store's seed task.
        preload: the records the preload variable holds.

    Returns:
        The name of every record the consumer's ``require.yml`` requires whose
        digest neither the store's own seed nor a seed include of the consumer
        before it fetches.
    """
    values = {variable: preload}
    tasks = load_yaml_str(core)
    targets = [gates.target(task) for task in tasks]
    end = targets.index(gates.REQUIRE)
    own = list(LookupModule().run([STORE_ROLE])[0].values())
    seeded = route._seeded(expression, "", own)
    for task in [
        t for t, at in zip(tasks[:end], targets[:end], strict=True) if at == SEED
    ]:
        if _runs(task, values):
            handed = gates.render(
                task["vars"]["models_seeded"], values, gates.no_lookup, native=True
            )
            seeded += route._seeded(expression, "", handed)
    held = {record["sha256"] for record in seeded}
    require = tasks[end]
    required = (
        gates.render(
            require["vars"]["models_required"], values, gates.no_lookup, native=True
        )
        if _runs(require, values)
        else []
    )
    return sorted(record["name"] for record in required if record["sha256"] not in held)


class TestPreloadSeed(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        patcher = unittest.mock.patch(
            "plugins.lookup.cache_artefacts.records", _records
        )
        patcher.start()
        cls.addClassCleanup(patcher.stop)

    def test_every_preload_model_a_consumer_requires_is_seeded_first(self) -> None:
        preload = [*_declared_preload(), ADDED]
        for role, variable in CONSUMERS.items():
            with self.subTest(role=role):
                self.assertEqual(
                    _unseeded(_core(role), variable, _expression(), preload), []
                )

    def test_an_undeclared_record_is_fetched_from_its_own_url(self) -> None:
        for base in ("", route.FRONTEND):
            with self.subTest(base=base):
                seeded = route._seeded(_expression(), base, [ADDED])
                self.assertEqual(seeded, [ADDED])

    def test_declared_records_seed_exactly_as_before(self) -> None:
        for base in ("", route.FRONTEND):
            for seeded in (list(_records("").values()), _declared_preload()):
                with self.subTest(base=base, records=len(seeded)):
                    self.assertEqual(
                        route._seeded(_expression(), base, seeded),
                        route._seeded(NAME_ONLY_SEED, base, seeded),
                    )

    def test_negative_control_a_missing_seed_or_a_name_only_seed_fails(
        self,
    ) -> None:
        preload = [*_declared_preload(), ADDED]
        for role, variable in CONSUMERS.items():
            with self.subTest(role=role):
                core = _core(role)
                unseeded = dump_yaml_str(
                    [task for task in load_yaml_str(core) if gates.target(task) != SEED]
                )
                self.assertEqual(
                    _unseeded(unseeded, variable, _expression(), preload),
                    [ADDED["name"]],
                )
                self.assertEqual(
                    _unseeded(core, variable, NAME_ONLY_SEED, preload),
                    [ADDED["name"]],
                )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
