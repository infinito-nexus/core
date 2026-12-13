from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

PATCH = (
    PROJECT_ROOT
    / "roles/web-app-gitea"
    / "files/patch/oauth2/account-linking-by-name.patch"
)
HUNK = re.compile(r"^@@ -(\d+),(\d+) \+(\d+),(\d+) @@")


def _diff_lines() -> list[str]:
    """Return the patch from its first file header on.

    Returns:
        The diff lines without the leading description.
    """
    lines = read_text(str(PATCH)).splitlines()
    return lines[next(i for i, line in enumerate(lines) if line.startswith("--- ")) :]


def _body(prefix: str) -> list[str]:
    """Return the hunk lines of one side of the patch.

    Args:
        prefix: ``"-"`` for removed or ``"+"`` for added lines.

    Returns:
        Those lines without their prefix.
    """
    return [
        line[1:]
        for line in _diff_lines()
        if line.startswith(prefix) and not line.startswith(("--- ", "+++ "))
    ]


class TestGiteaAccountLinkingPatch(unittest.TestCase):
    def test_the_primary_email_lookup_is_removed(self):  # nocheck: test.text-presence -- asserts on the parsed removed and added sides of the diff  # fmt: skip
        reason = (
            "createUserInContext links an OAuth2 sign-in to the account holding its "
            "primary email when no account has its name (gitea v28.2.0 "
            "routers/web/auth/auth.go:639), which hands any account to whoever holds "
            "its address at the identity provider"
        )
        self.assertTrue(
            any("GetIndividualUserByPrimaryEmail" in line for line in _body("-")),
            reason,
        )
        self.assertFalse(any("Email(ctx" in line for line in _body("+")), reason)

    def test_every_hunk_header_counts_its_lines(self):  # nocheck: test.text-presence -- recounts each parsed hunk against its header  # fmt: skip
        lines = _diff_lines()
        starts = [i for i, line in enumerate(lines) if HUNK.match(line)]
        self.assertTrue(starts)
        for position, start in enumerate(starts):
            end = starts[position + 1] if position + 1 < len(starts) else len(lines)
            body = lines[start + 1 : end]
            _, old, _, new = (int(group) for group in HUNK.match(lines[start]).groups())
            with self.subTest(hunk=lines[start]):
                self.assertEqual(
                    old, sum(1 for line in body if line[:1] in (" ", "-", ""))
                )
                self.assertEqual(
                    new, sum(1 for line in body if line[:1] in (" ", "+", ""))
                )


if __name__ == "__main__":
    unittest.main()
