from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-gitea"
PATCH = ROLE / "files/patch/oauth2/account-linking-by-name.patch"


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
    def test_the_patch_targets_only_the_account_linking_code(self):  # nocheck: test.text-presence -- parses the unified diff file headers  # fmt: skip
        headers = [line for line in _diff_lines() if line.startswith(("--- ", "+++ "))]
        self.assertEqual(
            headers,
            ["--- a/routers/web/auth/auth.go", "+++ b/routers/web/auth/auth.go"],
        )

    def test_an_email_only_collision_is_refused_on_the_sign_in_page(self):  # nocheck: test.text-presence -- asserts on the parsed added side of the diff  # fmt: skip
        added = "\n".join(_body("+"))
        self.assertIn('ctx.Flash.Error(ctx.Tr("form.email_been_used"))', added)
        self.assertIn('ctx.Redirect(setting.AppSubURL + "/user/login")', added)
        self.assertIn("return false", added)

    def test_the_build_applies_both_patches_in_order(self):
        variables = load_yaml_str(read_text(str(ROLE / ROLE_FILE_VARS_MAIN)))
        self.assertEqual(
            variables["GITEA_PATCH_FILES"],
            [
                "oauth2/redirect-uri-public-url.patch",
                "oauth2/account-linking-by-name.patch",
            ],
        )
        for name in variables["GITEA_PATCH_FILES"]:
            self.assertTrue((ROLE / "files/patch" / name).is_file(), name)
        dockerfile = read_text(str(ROLE / "files/Dockerfile"))
        self.assertIn("ARG GITEA_PATCH_FILES", dockerfile)
        self.assertIn("xargs git apply", dockerfile)
        self.assertIn(
            "GITEA_PATCH_FILES: \"{{ GITEA_PATCH_FILES | join(' ') }}\"",
            read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE)),
        )


if __name__ == "__main__":
    unittest.main()
