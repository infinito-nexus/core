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

SCRIPT = PROJECT_ROOT / "roles/web-app-openbao/files/shell/drop-shared-provision.sh"
WORKSPACE = "ws-0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
ROLE = f"auth/jwt/role/{WORKSPACE}-provision"
CHILD = f"auth/token/roles/{WORKSPACE}-transit-child"


class TestDropSharedProvision(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        install(self.scratch)
        write_state(self.scratch, {})

    def drop(
        self, claims: dict[str, object], allowed: list[str], **env: str
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            claims: what the provision role of the workspace binds.
            allowed: the policies its transit child token role allows.
            env: variables for the fake ``bao``.
        """
        write_access(
            self.scratch,
            {
                ROLE: {
                    "token_policies": [f"{WORKSPACE}-provision"],
                    "bound_claims": claims,
                },
                CHILD: {"allowed_policies": allowed},
            },
            ["default"],
        )
        return run(["sh", str(SCRIPT), "jwt"], {**install(self.scratch), **env})

    def removed(self) -> list[str]:
        return read_state(self.scratch).get("removed", [])

    def test_a_role_that_binds_no_template_goes(self) -> None:
        done = self.drop({"project_id": 7}, [f"{WORKSPACE}-transit"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.removed(), [ROLE], done.stderr)

    def test_a_refused_role_deletion_is_not_reported_as_a_change(self) -> None:
        done = self.drop(
            {"project_id": 7},
            [f"{WORKSPACE}-transit"],
            FAKE_BAO_REFUSE=f"delete {ROLE}",
        )
        self.assertNotIn("OPENBAO_CHANGED", done.stdout)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("permission denied", done.stderr)

    def test_a_refused_token_role_deletion_is_not_reported_as_a_change(self) -> None:
        done = self.drop(
            {"project_id": 7, "template_id": [73, 74]},
            [f"{WORKSPACE}-transit", f"{WORKSPACE}-provision"],
            FAKE_BAO_REFUSE=f"delete {CHILD}",
        )
        self.assertNotIn("OPENBAO_CHANGED", done.stdout)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("permission denied", done.stderr)

    def test_a_role_listing_that_is_no_table_fails_the_deploy(self) -> None:
        done = self.drop({"project_id": 7}, [f"{WORKSPACE}-transit"], BAO_FORMAT="json")
        self.assertEqual(self.removed(), [])
        self.assertNotEqual(
            done.returncode, 0, "the deploy passed over roles it could not read"
        )


if __name__ == "__main__":
    unittest.main()
