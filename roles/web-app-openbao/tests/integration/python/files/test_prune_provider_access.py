from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT

from .._fake_bao import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    install,
    read_state,
    run,
    write_access,
    write_state,
)

if TYPE_CHECKING:
    import subprocess

SCRIPT = PROJECT_ROOT / "roles/web-app-openbao/files/shell/prune-provider-access.sh"
WORKSPACE = "ws-0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
PROVIDERS = ("hetzner", "hetzner-dns", "incus")


def access(provider: str) -> str:
    return f"{WORKSPACE}-provision-{provider}"


def role(provider: str) -> str:
    return f"auth/jwt/role/{access(provider)}"


class TestPruneProviderAccess(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        install(self.scratch)
        write_state(self.scratch, {})
        write_access(
            self.scratch,
            {role(name): {"token_policies": [access(name)]} for name in PROVIDERS},
            ["default", *(access(name) for name in PROVIDERS)],
        )

    def prune(self, *kept: str, **env: str) -> subprocess.CompletedProcess[str]:
        return run(
            ["sh", str(SCRIPT), "jwt", WORKSPACE, *kept],
            {**install(self.scratch), **env},
        )

    def removed(self) -> list[str]:
        return read_state(self.scratch).get("removed", [])

    def test_a_provider_whose_name_only_starts_a_kept_one_goes(self) -> None:
        done = self.prune("hetzner-dns", "incus")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.removed(), [role("hetzner"), f"policy/{access('hetzner')}"]
        )

    def test_a_refused_role_deletion_is_not_reported_as_a_change(self) -> None:
        done = self.prune(
            "hetzner-dns", "incus", FAKE_BAO_REFUSE=f"delete {role('hetzner')}"
        )
        self.assertIn(role("hetzner"), read_state(self.scratch)["roles"])
        self.assertNotIn("OPENBAO_CHANGED", done.stdout)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("permission denied", done.stderr)

    def test_a_refused_policy_listing_fails_the_prune(self) -> None:
        done = self.prune(FAKE_BAO_REFUSE="policy list")
        self.assertIn(access("hetzner"), read_state(self.scratch)["policies"])
        self.assertNotEqual(
            done.returncode, 0, "the prune passed over policies it could not list"
        )

    def test_a_role_listing_that_is_no_table_fails_the_prune(self) -> None:
        done = self.prune(BAO_FORMAT="json")
        self.assertIn(role("hetzner"), read_state(self.scratch)["roles"])
        self.assertNotEqual(
            done.returncode, 0, "the prune passed over roles it could not read"
        )


if __name__ == "__main__":
    unittest.main()
