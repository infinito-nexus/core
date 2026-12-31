from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.legal.gateway import GATEWAY_ROLE, UPSTREAMS_FILE, load_upstreams
from utils.legal.vocabulary import load_vocabulary
from utils.roles.mapping import (
    ROLE_FILE_META_LEGAL,
    ROLE_FILE_META_SECRETS,
    ROLE_FILE_VARS_MAIN,
)

GATEWAY = PROJECT_ROOT / "roles" / GATEWAY_ROLE
KEY_SLOT = "_api_key"


class TestAiProviders(unittest.TestCase):
    def test_every_provider_of_the_gateway_has_a_recipient(self) -> None:
        upstreams = load_upstreams(PROJECT_ROOT, load_vocabulary(PROJECT_ROOT))
        providers = load_yaml(GATEWAY / ROLE_FILE_VARS_MAIN)["LITELLM_PROVIDER_KEYS"]
        self.assertEqual(
            sorted(upstreams),
            sorted(providers),
            f"{UPSTREAMS_FILE} and LITELLM_PROVIDER_KEYS must name the same providers",
        )

    def test_every_recipient_has_a_key_slot_that_carries_its_name(self) -> None:
        upstreams = load_upstreams(PROJECT_ROOT, load_vocabulary(PROJECT_ROOT))
        slots = load_yaml(GATEWAY / ROLE_FILE_META_SECRETS)["credentials"]
        self.assertEqual(
            sorted(name for name, entry in upstreams.items() if "role" not in entry),
            sorted(
                slot.removesuffix(KEY_SLOT) for slot in slots if slot.endswith(KEY_SLOT)
            ),
            f"LEGAL_AI_KEYED_PROVIDERS reads the provider from <provider>{KEY_SLOT}",
        )

    def test_a_provider_led_to_a_role_leaves_its_recipients_to_the_instance(
        self,
    ) -> None:
        upstreams = load_upstreams(PROJECT_ROOT, load_vocabulary(PROJECT_ROOT))
        for provider, entry in upstreams.items():
            if "role" not in entry:
                continue
            with self.subTest(provider=provider):
                declaration = load_yaml(
                    PROJECT_ROOT / "roles" / entry["role"] / ROLE_FILE_META_LEGAL
                )
                self.assertIn(
                    "instance",
                    [item["recipients"] for item in declaration["processing"]],
                )


if __name__ == "__main__":
    unittest.main()
