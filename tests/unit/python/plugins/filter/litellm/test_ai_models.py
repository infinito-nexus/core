from __future__ import annotations

import unittest

from ansible.errors import AnsibleFilterError

from plugins.filter.litellm.ai_models import (
    STORE_ROLE,
    ai_models,
    ai_models_for_host,
    declared_local_models,
)
from plugins.filter.litellm.local_model import PIN_KEYS, local_model_refusal
from utils.cache import hosts
from utils.cache.artefacts import records
from utils.cache.yaml import load_yaml_any
from utils.models.schema import read
from utils.roles.mapping import ROLE_FILE_META_SERVICES

COMMIT = "c" * 40
SHA = "d" * 64
URL = f"https://huggingface.co/org/small-GGUF/resolve/{COMMIT}/small-q4_0.gguf"
ARTEFACTS = {
    "small-file": {
        "name": "small-file",
        "upstream": URL,
        "url": URL,
        "revision": COMMIT,
        "sha256": SHA,
        "bytes": 800 * 1024**2,
    }
}
REMOTE = {
    "kind": "remote",
    "purpose": "chat",
    "provider": "openai",
    "family": "fixture",
    "model": "openai/fixture",
    "alias": "openai/fixture",
    "version": "1.0.0",
    "requires": {},
    "rank": {"chat": 1},
}
SMALL = {
    "kind": "huggingface",
    "purpose": "chat",
    "repo": "org/small-GGUF",
    "alias": "small:1b",
    "context": 4096,
    "requires": {"arch": ["amd64", "arm64"]},
    "rank": {"chat": 1},
    "serve": {"name": "small-1b", "file": "small-q4_0.gguf", "quant": "q4_0"},
}
BACKUP = {
    "kind": "ollama",
    "purpose": "chat",
    "tag": "backup:2b",
    "digest": "sha256:" + "e" * 64,
    "requires": {"arch": ["amd64", "arm64"], "ram_mb": 1001, "accel": ["cpu"]},
    "rank": {"chat": 2},
}
LARGE = {
    "kind": "huggingface",
    "purpose": "chat",
    "repo": "org/large",
    "requires": {"arch": ["amd64"], "ram_mb": 12000, "accel": ["cuda"]},
    "rank": {"chat": 1},
}
EMBED = {**BACKUP, "purpose": "embed", "rank": {"embed": 1}, "tag": "embed:1"}
CANDIDATES = {
    "api": REMOTE,
    "small": SMALL,
    "backup": BACKUP,
    "large": LARGE,
    "embed": EMBED,
}


class TestAiModels(unittest.TestCase):
    def test_a_remote_model_becomes_its_route_declaration(self) -> None:
        self.assertEqual(
            ai_models({"api": REMOTE}),
            [
                {
                    "alias": "openai/fixture",
                    "model": "openai/fixture",
                    "provider": "openai",
                }
            ],
        )

    def test_a_null_model_is_dropped_and_order_is_kept(self) -> None:
        second = {**REMOTE, "alias": "second"}
        models = {"api": None, "two": second, "one": REMOTE}
        self.assertEqual(
            [entry["alias"] for entry in ai_models(models)],
            ["second", "openai/fixture"],
        )

    def test_kind_and_purpose_narrow_the_list(self) -> None:
        self.assertEqual(len(ai_models(CANDIDATES, ARTEFACTS, kind="remote")), 1)
        self.assertEqual(
            [
                entry["key"]
                for entry in ai_models(CANDIDATES, ARTEFACTS, purpose="embed")
            ],
            ["embed"],
        )

    def test_a_served_file_becomes_the_pinned_local_entry(self) -> None:
        [entry] = ai_models({"small": SMALL}, ARTEFACTS)
        self.assertEqual(entry["artefact"], "small-file")
        self.assertEqual(entry["file"], SMALL["serve"]["file"])
        self.assertEqual(
            {key: entry[key] for key in PIN_KEYS},
            {key: ARTEFACTS["small-file"][key] for key in PIN_KEYS},
        )
        self.assertEqual(local_model_refusal(entry), "")

    def test_a_served_file_no_artefact_carries_is_refused(self) -> None:
        with self.assertRaisesRegex(AnsibleFilterError, "0 artefacts"):
            ai_models({"small": SMALL}, {})

    def test_an_entry_that_is_neither_mapping_nor_null_is_refused(self) -> None:
        with self.assertRaisesRegex(AnsibleFilterError, "neither"):
            ai_models({"api": "openai/fixture"})
        with self.assertRaisesRegex(AnsibleFilterError, "not a mapping"):
            ai_models([REMOTE])


def _pick(arch: str, memory_mb: int, **host) -> list[str]:
    return list(
        ai_models_for_host(CANDIDATES, arch, memory_mb, artefacts=ARTEFACTS, **host)
    )


class TestAiModelsForHost(unittest.TestCase):
    def test_an_arm64_cpu_host_with_4_gb_gets_the_small_models(self) -> None:
        picked = _pick("arm64", 8192, mem_limit="4g")
        self.assertEqual(picked, ["small", "backup", "embed"])

    def test_an_amd64_gpu_host_gets_its_larger_model_first(self) -> None:
        picked = _pick("amd64", 65536, accel=["cuda"], mem_limit="16g")
        self.assertEqual(picked[0], "large")

    def test_a_model_needing_an_accelerator_the_host_lacks_is_skipped(self) -> None:
        self.assertNotIn("large", _pick("amd64", 65536))

    def test_a_model_for_another_architecture_is_skipped(self) -> None:
        self.assertNotIn("large", _pick("arm64", 65536, accel=["cuda"]))

    def test_the_container_limit_bounds_the_models_taken_together(self) -> None:
        self.assertEqual(_pick("arm64", 8192, mem_limit="1g"), ["small"])

    def test_a_model_without_ram_mb_needs_the_size_of_its_files(self) -> None:
        self.assertNotIn("small", _pick("arm64", 799))
        self.assertIn("small", _pick("arm64", 800))

    def test_a_remote_model_is_never_picked(self) -> None:
        self.assertNotIn("api", _pick("amd64", 65536, accel=["cuda"]))

    def test_an_inventory_list_replaces_the_pick_in_its_own_order(self) -> None:
        picked = _pick("amd64", 1, pick=["backup", "large"])
        self.assertEqual(picked, ["backup", "large"])

    def test_an_empty_inventory_list_keeps_the_hardware_pick(self) -> None:
        self.assertEqual(_pick("arm64", 8192, pick=[]), _pick("arm64", 8192))

    def test_a_picked_key_no_model_declares_is_refused(self) -> None:
        with self.assertRaisesRegex(AnsibleFilterError, "ghost"):
            _pick("amd64", 1, pick=["ghost"])

    def test_a_kernel_machine_name_is_refused(self) -> None:
        with self.assertRaisesRegex(AnsibleFilterError, "x86_64"):
            _pick("x86_64", 65536)


def _shipped_aliases(arch: str, memory_mb: int, mem_limit: str) -> list[str]:
    artefacts = records("")
    picked = ai_models_for_host(
        read(hosts.ROLES_DIR / STORE_ROLE),
        arch,
        memory_mb,
        mem_limit=mem_limit,
        artefacts=artefacts,
    )
    return [entry["alias"] for entry in ai_models(picked, artefacts, purpose="chat")]


def _runs_on(arch: str) -> list[str]:
    manifest = read(hosts.ROLES_DIR / STORE_ROLE)
    return [
        entry["alias"]
        for entry in manifest.values()
        if entry["purpose"] == "chat"
        and arch in (entry["requires"].get("arch") or [arch])
    ]


class TestShippedPick(unittest.TestCase):
    def test_a_big_amd64_host_serves_every_model_built_for_amd64(self) -> None:
        services = load_yaml_any(
            str(hosts.ROLES_DIR / "svc-ai-ollama" / ROLE_FILE_META_SERVICES)
        )
        aliases = _shipped_aliases("amd64", 65536, services["ollama"]["mem_limit"])
        self.assertEqual(aliases, _runs_on("amd64"))

    def test_a_small_arm64_host_adds_the_models_built_only_for_arm64(self) -> None:
        small = _shipped_aliases("arm64", 8192, "4g")
        only_arm64 = sorted(set(_runs_on("arm64")) - set(_runs_on("amd64")))
        self.assertTrue(only_arm64)
        self.assertEqual(sorted(small), sorted(_runs_on("arm64")))

    def test_both_hosts_default_to_the_same_first_model(self) -> None:
        self.assertEqual(
            _shipped_aliases("arm64", 8192, "4g")[0],
            _shipped_aliases("amd64", 65536, "8g")[0],
        )

    def test_a_declared_think_reaches_the_served_entry(self) -> None:
        artefacts = records("")
        picked = ai_models_for_host(
            read(hosts.ROLES_DIR / STORE_ROLE), "arm64", 8192, mem_limit="4g"
        )
        served = ai_models(picked, artefacts, purpose="chat")
        manifest = read(hosts.ROLES_DIR / STORE_ROLE)
        declared = {
            entry["alias"]: entry["serve"]["think"]
            for entry in manifest.values()
            if "think" in (entry.get("serve") or {})
        }
        self.assertTrue(declared)
        self.assertEqual(
            {entry["alias"]: entry["think"] for entry in served if "think" in entry},
            declared,
        )


class TestDeclaredLocalModels(unittest.TestCase):
    def test_every_shipped_local_model_is_pinned(self) -> None:
        models = declared_local_models()
        self.assertTrue(models)
        for model in models:
            with self.subTest(alias=model["alias"]):
                self.assertEqual(local_model_refusal(model), "")


if __name__ == "__main__":
    unittest.main()
