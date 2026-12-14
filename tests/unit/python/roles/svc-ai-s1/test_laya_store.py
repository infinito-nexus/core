from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path, PurePosixPath

from jinja2 import ChainableUndefined, Environment, FunctionLoader, nodes
from jinja2.nativetypes import NativeEnvironment

from plugins.filter.dotenv import FilterModule as DotenvFilters
from utils import PROJECT_ROOT
from utils.cache.artefacts import records
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_MODELS, ROLE_FILE_META_SERVICES

gates = importlib.import_module(
    "tests.unit.python.roles.svc-ai-models.test_engine_gates"
)
jeff = importlib.import_module("tests.unit.python.roles.svc-ai-s1.test_jeff_store")

ROLE = "svc-ai-s1"
FLAVOR = "laya"
LAYA_MODEL = "laya"
JEFF_MODEL = "gliformer-large-v1"
SERVICES = PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES
MODELS = PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_MODELS
PLUGIN = PROJECT_ROOT / "roles" / ROLE / "filter_plugins" / "s1_models.py"
SEED = PROJECT_ROOT / "roles" / "svc-ai-models" / "library" / "artefact_store.py"
LAYA_EXIT = "\texit 0\n"
LAYA_DOWNLOAD = '\thf download "convaiinnovations/laya"\n'
LOADED_FILES = ("rl_agent_config.json", "model.safetensors")
LOADED_DIRS = ("tokenizer", "encoder")
OFFLINE_LINE = "HF_HUB_OFFLINE=1\n"
REVISION_LINE = "LAYA_REVISION={{ S1_LAYA_REVISION }}\n"
SOURCES_KEY = "LAYA_EXTRA_MODELS"
DIGESTS_KEY = "LAYA_SHA256_DIGESTS"
RESOLVED = (
    "S1_MODEL_REPO",
    "S1_ARTEFACTS",
    "S1_STORED",
    "S1_LAYA_STORE",
    "S1_LAYA_REVISION",
)
DOTENV = DotenvFilters().filters()


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PLUGIN_MODULE = _load("s1_models", PLUGIN)
SEED_MODULE = _load("svc_ai_models_artefact_store", SEED)
FILTERS = PLUGIN_MODULE.FilterModule().filters()


def _services() -> dict:
    return load_yaml_str(read_text(str(SERVICES)))["s1"]


def _repo(key: str) -> str:
    return load_yaml_str(read_text(str(MODELS)))[key]["repo"]


def _declared(dropped: str = "") -> dict[str, dict]:
    return {
        name: record
        for name, record in records("").items()
        if record["role"] == ROLE and name != dropped
    }


def _laya_records(declared: dict[str, dict]) -> list[dict]:
    return FILTERS["s1_model_artefacts"](declared.values(), _repo(LAYA_MODEL))


def _unread(digests: dict[str, str]) -> list[str]:
    """Args:
        digests: one checkpoint's ``{path: sha256}``.

    Returns:
        Every file or directory laya's loader reads that the store lacks.
    """
    paths = [PurePosixPath(path) for path in digests]
    return [name for name in LOADED_FILES if PurePosixPath(name) not in paths] + [
        name for name in LOADED_DIRS if not any(path.parts[0] == name for path in paths)
    ]


def _seeded(root: Path) -> list[dict]:
    """Args:
        root: an empty directory standing in for the model store.

    Returns:
        The laya records, each digest and size made to match a body derived
        from its url, after the store role's seed laid them out under root.
    """
    seeded = []
    for record in _laya_records(_declared()):
        body = record["url"].encode()
        seeded.append(
            {**record, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)}
        )
    bodies = {record["url"]: record["url"].encode() for record in seeded}
    SEED_MODULE.store(root, seeded, lambda url, part: part.write_bytes(bodies[url]))
    return seeded


def _unverified(store: dict) -> list[str]:
    """Args:
        store: what ``s1_laya_checkpoints`` returns.

    Returns:
        Every checkpoint file laya's ``verify_digests`` would refuse: missing
        under the checkpoint's source, or hashing to another digest.
    """
    found = []
    for name, digests in store["digests"].items():
        for path, digest in digests.items():
            file = Path(store["sources"].get(name, ""), path)
            if not file.is_file():
                found.append(f"{name}: {path} is missing")
                continue
            body = file.read_bytes()  # nocheck: cache-read tempdir
            if hashlib.sha256(body).hexdigest() != digest:
                found.append(f"{name}: {path} hashes to another digest")
    return found


def _render(source: str, values: dict, native: bool):
    environment = (NativeEnvironment if native else Environment)(
        loader=FunctionLoader(lambda _name: ""), undefined=ChainableUndefined
    )
    environment.filters.update(
        FILTERS,
        bool=gates.ansible_bool,
        to_json=json.dumps,
        dotenv_quote=DOTENV["dotenv_quote"],
        path_join=lambda parts: str(PurePosixPath(*parts)),
    )
    for node in environment.parse(source).find_all(nodes.Filter):
        environment.filters.setdefault(node.name, lambda value, *_a, **_k: value)

    def lookup(name, *terms, **_kwargs):
        if (name, terms) != ("cache_artefacts", (ROLE,)):
            raise AssertionError(f"{ROLE} looks up {name}{terms}")
        return values["manifest"]

    environment.globals["lookup"] = lookup
    return environment.from_string(source).render(**values)


def _laya_env(env_template: str, stored: bool = True) -> dict[str, str]:
    """Args:
        env_template: the role's env template.
        stored: whether the store declares the role's artefacts.

    Returns:
        Each ``KEY=value`` line the laya flavor renders, its vars resolved
        through the role's own filters from the declared artefacts.
    """
    services = _services()
    declared = gates.sources(ROLE)["vars"]
    variables = load_yaml_str(declared)
    values = {
        "application_id": ROLE,
        "AI_MODELS_STORE_PATH": gates.STORE,
        "S1_FLAVOR": FLAVOR,
        "S1_LAYA_REPO": _repo(LAYA_MODEL),
        "S1_LAYA_CHECKPOINTS": services["laya"]["checkpoints"],
        "S1_JEFF_MODEL_REPO": _repo(JEFF_MODEL),
        "manifest": _declared() if stored else {},
    }
    for name in RESOLVED:
        values[name] = _render(variables[name], values, native=True)
    rendered = _render(env_template, values, native=False)
    return dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)


def _disagreements(env: dict[str, str]) -> list[str]:
    """Args:
        env: the rendered laya env.

    Returns:
        Every way the checkpoint sources and digests laya is handed disagree
        with each other or with the declared artefacts: a value that does not
        parse, a model named by one map only, or a digest that is not the
        declared one of the file it names under its source.
    """
    try:
        sources = json.loads(DOTENV["dotenv_unquote"](env[SOURCES_KEY]))
        digests = json.loads(DOTENV["dotenv_unquote"](env[DIGESTS_KEY]))
    except (KeyError, ValueError) as error:
        return [f"unreadable: {error!r}"]
    if set(sources) != set(digests) or not sources:
        return [f"models {sorted(sources)} != {sorted(digests)}"]
    declared = {
        str(PurePosixPath(gates.STORE, record["tree"])): record["sha256"]
        for record in _declared().values()
    }
    return [
        f"{name}: {path}"
        for name, files in digests.items()
        for path, digest in files.items()
        if declared.get(str(PurePosixPath(sources[name], path))) != digest
    ]


def _revisions() -> set[str]:
    return {record["revision"] for record in _laya_records(_declared())}


class TestLayaBuild(unittest.TestCase):
    def test_the_laya_build_fetches_no_model(self) -> None:
        build = read_text(str(jeff.BUILD))
        fetchers = set(jeff._programs(build, FLAVOR)) & set(jeff.MODEL_FETCHERS)
        self.assertEqual(fetchers, set())

    def test_negative_control_a_laya_build_time_download_is_caught(self) -> None:
        build = read_text(str(jeff.BUILD))
        downloading = build.replace(LAYA_EXIT, LAYA_DOWNLOAD + LAYA_EXIT, 1)
        self.assertNotEqual(downloading, build)
        self.assertIn("hf", jeff._programs(downloading, FLAVOR))


class TestLayaStoreLayout(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.seeded = _seeded(self.root)
        self.store = FILTERS["s1_laya_checkpoints"](
            self.seeded, _services()["laya"]["checkpoints"], str(self.root)
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_every_checkpoint_verifies_from_the_seeded_store(self) -> None:
        self.assertEqual(_unverified(self.store), [])
        for entry in _services()["laya"]["checkpoints"]:
            with self.subTest(checkpoint=entry["name"]):
                self.assertEqual(_unread(self.store["digests"][entry["name"]]), [])

    def test_negative_control_a_dropped_subfolder_is_caught(self) -> None:
        for entry in _services()["laya"]["checkpoints"]:
            if not entry["subfolder"]:
                continue
            with self.subTest(checkpoint=entry["name"]):
                source = Path(self.store["sources"][entry["name"]])
                dropped = {**self.store["sources"], entry["name"]: str(source.parent)}
                self.assertTrue(_unverified({**self.store, "sources": dropped}))

    def test_negative_control_swapped_checkpoints_are_caught(self) -> None:
        names = list(self.store["sources"])
        self.assertGreater(len(names), 1)
        values = list(self.store["sources"].values())
        swapped = dict(zip(names, values[1:] + values[:1], strict=True))
        self.assertTrue(_unverified({**self.store, "sources": swapped}))

    def test_negative_control_an_unpinned_checkpoint_file_is_caught(self) -> None:
        dropped = "laya--multilingual--model.safetensors"
        self.assertIn(dropped, _declared())
        store = FILTERS["s1_laya_checkpoints"](
            _laya_records(_declared(dropped)),
            _services()["laya"]["checkpoints"],
            gates.STORE,
        )
        self.assertEqual(
            _unread(store["digests"]["multilingual"]), ["model.safetensors"]
        )

    def test_a_record_outside_every_checkpoint_is_refused(self) -> None:
        record = {
            "name": "x",
            "root": "tree/h/o/r/resolve/0",
            "tree": "tree/h/o/r/resolve/0/model.safetensors",
            "sha256": "0" * 64,
        }
        with self.assertRaises(PLUGIN_MODULE.AnsibleFilterError):
            FILTERS["s1_laya_checkpoints"](
                [record], [{"name": "multilingual", "subfolder": "multilingual"}], "/s"
            )


class TestLayaEnv(unittest.TestCase):
    def test_the_sources_and_digests_laya_is_handed_agree(self) -> None:
        env = _laya_env(gates.sources(ROLE)["env"])
        self.assertEqual(_disagreements(env), [])
        self.assertEqual(
            set(json.loads(DOTENV["dotenv_unquote"](env[SOURCES_KEY]))),
            set(env["LAYA_MODELS"].split(",")),
        )

    def test_negative_control_a_dropped_env_line_is_caught(self) -> None:
        template = gates.sources(ROLE)["env"]
        for key in (SOURCES_KEY, DIGESTS_KEY):
            with self.subTest(dropped=key):
                lines = template.splitlines(keepends=True)
                kept = "".join(line for line in lines if not line.startswith(key))
                self.assertNotEqual(kept, template)
                self.assertTrue(_disagreements(_laya_env(kept)))

    def test_a_stored_laya_starts_offline_at_the_declared_revision(self) -> None:
        template = gates.sources(ROLE)["env"]
        stored, unstored = _laya_env(template), _laya_env(template, stored=False)
        self.assertEqual(len(_revisions()), 1)
        self.assertEqual({stored.get("LAYA_REVISION")}, _revisions())
        self.assertEqual(stored.get("HF_HUB_OFFLINE"), "1")
        self.assertNotIn("HF_HUB_OFFLINE", unstored)

    def test_negative_control_the_reviewed_alias_is_not_the_declared_revision(
        self,
    ) -> None:
        template = gates.sources(ROLE)["env"]
        aliased = template.replace(REVISION_LINE, "LAYA_REVISION=reviewed\n")
        self.assertNotEqual(aliased, template)
        self.assertNotEqual({_laya_env(aliased).get("LAYA_REVISION")}, _revisions())

    def test_negative_control_a_laya_left_online_is_caught(self) -> None:
        template = gates.sources(ROLE)["env"]
        start = template.index("{% if S1_FLAVOR == 'laya' %}")
        online = template[:start] + template[start:].replace(OFFLINE_LINE, "", 1)
        self.assertNotEqual(online, template)
        self.assertNotEqual(_laya_env(online).get("HF_HUB_OFFLINE"), "1")


if __name__ == "__main__":
    unittest.main()
