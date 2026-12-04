"""The baseline checkout of a migration row fails where its git step fails."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest

from utils.cache.files import PROJECT_ROOT

HELPER = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "migration.sh"
TAG = "v1.2.3"

CHECKOUT = """\
. "$1"
git() {
	case "$3" in
	rev-parse) [ "${HAVE_TAG}" = true ] ;;
	"${FAIL}") return 1 ;;
	*) return 0 ;;
	esac
}
rc=0
out="$(migration_checkout)" || rc=$?
printf '%s|%s\\n' "${rc}" "${out}"
"""


def _checkout(*, have_tag: bool, fail: str) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as runner_temp:
        env = {
            **os.environ,
            "INFINITO_MIGRATION_BASELINE": TAG,
            "RUNNER_TEMP": runner_temp,
            "HAVE_TAG": "true" if have_tag else "false",
            "FAIL": fail,
        }
        result = subprocess.run(
            ["bash", "-c", CHECKOUT, "checkout", str(HELPER)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
    rc, _, out = result.stdout.strip().partition("|")
    return int(rc), out, result.stderr


class TestMigrationCheckout(unittest.TestCase):
    def test_a_failed_tag_fetch_fails_the_checkout(self) -> None:
        rc, out, err = _checkout(have_tag=False, fail="fetch")
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn(f"cannot fetch baseline tag {TAG}", err)

    def test_a_failed_worktree_add_fails_the_checkout(self) -> None:
        rc, out, err = _checkout(have_tag=True, fail="worktree")
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn(f"cannot check out baseline {TAG}", err)

    def test_a_present_tag_yields_the_checkout_path(self) -> None:
        rc, out, _ = _checkout(have_tag=True, fail="none")
        self.assertEqual(rc, 0)
        self.assertTrue(out.endswith(f"/infinito-baseline-{TAG}"))


if __name__ == "__main__":
    unittest.main()
