from __future__ import annotations

import unittest

from utils.roles.mapping import (
    ROLE_FILE_META_MODELS,
    ROLE_FILE_META_NETWORKS,
    ROLE_FILE_META_SERVICES,
)
from utils.storage.constrained import STORE_ROLE
from utils.update.models.bump import Bump
from utils.update.models.rewrite import apply, floor_update, set_child

from ._fake import HUB_NETWORKS_HEAD, NEW, OLD, FakeRoles, hub_url

MANIFEST = (
    "---\n"
    "mini:\n"
    "  kind: remote\n"
    "  model: openai/gpt-5.4-mini\n"
    "  alias: openai/gpt-5.4-mini # nocheck: model-id fixture\n"
    "  deprecates: 2027-01-14\n"
    "  rank: {chat: 1}\n"
    "other:\n"
    "  kind: remote\n"
    "  model: openai/gpt-5.4-mini\n"
)
NETWORKS = (
    HUB_NETWORKS_HEAD + "    tiny.gguf:\n"
    "      url:\n"
    f"        {hub_url(OLD, 'tiny.gguf')}\n"
    f'      revision: "{OLD}"\n'
    f'      sha256: "{"a" * 64}"\n'
    '      bytes: "100"\n'
)


class TestSetChild(unittest.TestCase):
    def test_values_keep_their_quoting_comment_and_line_layout(self) -> None:
        lines = NETWORKS.splitlines()
        start = lines.index("    tiny.gguf:")
        set_child(lines, start, "url", hub_url(NEW, "tiny.gguf"))
        set_child(lines, start, "revision", NEW)
        self.assertIn(f"        {hub_url(NEW, 'tiny.gguf')}", lines)
        self.assertIn(f'      revision: "{NEW}"', lines)

    def test_a_key_is_replaced_added_and_dropped_inside_its_own_block(self) -> None:
        lines = MANIFEST.splitlines()
        set_child(lines, 1, "alias", "openai/gpt-5.5-mini")
        set_child(lines, 1, "deprecates", None)
        set_child(lines, 1, "version", "5.5.0")
        self.assertIn("  alias: openai/gpt-5.5-mini # nocheck: model-id fixture", lines)
        self.assertNotIn("  deprecates: 2027-01-14", lines)
        self.assertEqual(lines.index("  version: 5.5.0"), lines.index("other:") - 1)
        self.assertEqual(lines[-1], "  model: openai/gpt-5.4-mini")


class TestApply(unittest.TestCase):
    def test_a_bump_rewrites_its_model_and_files_only(self) -> None:
        with FakeRoles() as fake:
            fake.write("svc-a", ROLE_FILE_META_MODELS, MANIFEST)
            fake.write("svc-a", ROLE_FILE_META_NETWORKS, NETWORKS)
            files = {"tiny.gguf": {"revision": NEW, "bytes": "200"}}
            bump = Bump(
                "svc-a", "other", "minor", {"model": "openai/gpt-5.5-mini"}, files
            )
            changed = apply([bump])
            self.assertEqual({p.name for p in changed}, {"models.yml", "networks.yml"})
            manifest = fake.text("svc-a", ROLE_FILE_META_MODELS)
            self.assertEqual(manifest.count("openai/gpt-5.5-mini"), 1)
            self.assertTrue(manifest.endswith("  model: openai/gpt-5.5-mini\n"))
            networks = fake.text("svc-a", ROLE_FILE_META_NETWORKS)
            self.assertIn('      bytes: "200"\n', networks)
            self.assertEqual(apply([bump]), [])


class TestFloor(unittest.TestCase):
    def test_the_store_floor_follows_the_pinned_bytes(self) -> None:
        with FakeRoles() as fake:
            fake.write(STORE_ROLE, ROLE_FILE_META_NETWORKS, NETWORKS)
            fake.write(
                STORE_ROLE, ROLE_FILE_META_SERVICES, "models:\n  min_storage: 7\n"
            )
            self.assertEqual(floor_update().name, "services.yml")
            self.assertIn(
                "min_storage: 100\n", fake.text(STORE_ROLE, ROLE_FILE_META_SERVICES)
            )
            fake.write(
                STORE_ROLE, ROLE_FILE_META_SERVICES, "models:\n  min_storage: 100\n"
            )
            self.assertIsNone(floor_update())

    def test_negative_control_without_a_store_role_nothing_moves(self) -> None:
        with FakeRoles() as fake:
            fake.write("svc-a", ROLE_FILE_META_NETWORKS, NETWORKS)
            self.assertIsNone(floor_update())


if __name__ == "__main__":
    unittest.main()
