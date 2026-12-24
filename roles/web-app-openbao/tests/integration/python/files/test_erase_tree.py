from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from utils.cache.files import PROJECT_ROOT

from .._fake_bao import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    install,
    read_state,
    run,
    write_state,
)

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
SCRIPT = ROLE_DIR / "files/shell/erase-tree.sh"
A = "ws-0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
B = "ws-9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f"
SEEDED = {
    "tenant": {
        f"{A}/ssh": ["v1", "v2", "v3"],
        f"{A}/apps/nextcloud/admin": ["v1"],
        f"{A}/apps/nextcloud/db": ["v1", "v2"],
        f"{A}-provision/dns": ["v1"],
        f"{B}/ssh": ["v1"],
        f"{B}-provision/dns": ["v1", "v2"],
    },
    "platform": {"store/hostkeys/" + A + "/host/22": ["v1"]},
}


def erase(scratch: Path, prefix: str, **env: str) -> Any:
    return run(
        ["sh", str(SCRIPT), "tenant", prefix],
        {**install(scratch), **env},
    )


class TestDestroyErasesTheWorkspaceSecrets(unittest.TestCase):
    def setUp(self) -> None:
        self._scratch = tempfile.TemporaryDirectory()
        self.scratch = Path(self._scratch.name)
        install(self.scratch)
        write_state(self.scratch, SEEDED)

    def tearDown(self) -> None:
        self._scratch.cleanup()

    def test_destroy_erases_every_version_below_both_prefixes(self) -> None:
        for prefix in (f"{A}/", f"{A}-provision/"):
            completed = erase(self.scratch, prefix)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn("OPENBAO_CHANGED", completed.stdout)
        remaining = read_state(self.scratch)["kv"]["tenant"]
        self.assertEqual(
            remaining,
            {f"{B}/ssh": ["v1"], f"{B}-provision/dns": ["v1", "v2"]},
        )

    def test_every_key_goes_through_its_metadata(self) -> None:
        erase(self.scratch, f"{A}/")
        self.assertEqual(
            sorted(read_state(self.scratch)["deleted"]),
            sorted(
                f"tenant/{key}" for key in SEEDED["tenant"] if key.startswith(f"{A}/")
            ),
        )

    def test_the_prefix_of_one_workspace_never_reaches_a_longer_id(self) -> None:
        erase(self.scratch, f"{A}/")
        self.assertIn(f"{A}-provision/dns", read_state(self.scratch)["kv"]["tenant"])

    def test_an_erased_workspace_erases_again_without_change(self) -> None:
        erase(self.scratch, f"{A}/")
        completed = erase(self.scratch, f"{A}/")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertNotIn("OPENBAO_CHANGED", completed.stdout)

    def test_a_refused_listing_fails_the_destroy(self) -> None:
        completed = erase(self.scratch, f"{A}/", FAKE_BAO_DENY="1")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn(f"{A}/ssh", read_state(self.scratch)["kv"]["tenant"])

    def test_a_prefix_without_its_slash_is_refused(self) -> None:
        completed = erase(self.scratch, A)
        self.assertEqual(completed.returncode, 64)
        self.assertEqual(read_state(self.scratch)["deleted"], [])

    def test_no_secret_value_reaches_the_output(self) -> None:
        completed = erase(self.scratch, f"{A}/")
        for version in ("v1", "v2", "v3"):
            self.assertNotIn(version, completed.stdout + completed.stderr)

    def test_a_key_with_a_blank_a_star_or_a_backslash_is_erased_as_itself(self) -> None:
        odd = [f"{A}/my app/*", f"{A}/domain\\admin"]
        write_state(self.scratch, {"tenant": {key: ["v1"] for key in odd}})
        completed = erase(self.scratch, f"{A}/")
        state = read_state(self.scratch)
        self.assertEqual(
            sorted(state["deleted"]),
            sorted(f"tenant/{key}" for key in odd),
            completed.stderr,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_a_refused_deletion_in_a_folder_is_not_reported_as_a_change(self) -> None:
        refused = f"{A}/apps/nextcloud/db"
        completed = erase(
            self.scratch,
            f"{A}/",
            FAKE_BAO_REFUSE=f"kv metadata delete -mount=tenant {refused}",
        )
        state = read_state(self.scratch)
        self.assertIn(refused, state["kv"]["tenant"])
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        self.assertIn("permission denied", completed.stderr)
        self.assertEqual(
            completed.stdout.count("OPENBAO_CHANGED"),
            len(state["deleted"]),
            "each reported change is one deletion that happened",
        )

    def test_a_key_written_again_during_the_erasure_fails_the_destroy(self) -> None:
        completed = erase(self.scratch, f"{A}/", FAKE_BAO_REWRITTEN=f"{A}/ssh")
        self.assertIn(f"{A}/ssh", read_state(self.scratch)["kv"]["tenant"])
        self.assertNotEqual(
            completed.returncode, 0, "the destroy passed over a secret that is left"
        )

    def test_a_listing_that_is_no_table_erases_nothing(self) -> None:
        completed = erase(self.scratch, f"{A}/", BAO_FORMAT="json")
        self.assertEqual(read_state(self.scratch)["deleted"], [])
        self.assertNotEqual(completed.returncode, 0, completed.stdout)


if __name__ == "__main__":
    unittest.main()
