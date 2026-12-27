from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-friendica/files/shell/patch/local_config.sh"
DATABASE = {
    "PATCH_HOSTNAME": "mariadb:3306",
    "PATCH_DATABASE": "friendica",
    "PATCH_USERNAME": "friendica",
    "PATCH_PASSWORD": "new-secret",
    "PATCH_URL": "https://friendica.example",
}


def _config(*, password: str, admin_mail: str) -> str:
    """Args:
    password: the PHP source of the database password.
    admin_mail: the PHP source of ``config.admin_email``.
    """
    return f"""<?php
return [
\t'database' => [
\t\t'hostname' => 'mariadb:3306',
\t\t'username' => 'friendica',
\t\t'password' => '{password}',
\t\t'database' => 'friendica',
\t\t'charset' => 'utf8mb4',
\t],
\t'config' => [
\t\t'admin_email' => '{admin_mail}',
\t\t'sitename' => 'Friendica Social Network',
\t],
\t'system' => [
\t\t'url' => 'https://friendica.example',
\t],
];
"""


class TestLocalConfig(unittest.TestCase):
    def _patch(self, before: str, admin_mail: str) -> tuple[str, str]:
        """Args:
        before: content of local.config.php before the script runs.
        admin_mail: comma-separated administrator addresses, unescaped.

        Returns:
        The content afterwards and what the script printed.
        """
        with TemporaryDirectory() as directory:
            config = Path(directory) / "local.config.php"
            config.write_text(before, encoding="utf-8")
            result = subprocess.run(
                ["sh", str(SCRIPT), str(config)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
                env={
                    "PATH": "/usr/bin:/bin",
                    "PATCH_ADMIN_MAIL": admin_mail,
                    **DATABASE,
                },
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return read_text(str(config)), result.stdout.strip()

    def test_an_update_replaces_the_administrators_of_the_first_install(self):
        before = _config(password="old-secret", admin_mail="administrator@old.example")
        addresses = "platformadmin@new.example,administrator@new.example"
        after, output = self._patch(before, addresses)
        self.assertEqual(after, _config(password="new-secret", admin_mail=addresses))
        self.assertEqual(output, "PATCHED")

    def test_a_matching_file_stays_untouched(self):
        before = _config(password="new-secret", admin_mail="admin@new.example")
        self.assertEqual(self._patch(before, "admin@new.example"), (before, ""))

    def test_an_address_never_leaves_its_php_string(self):
        address = "o'b\\r&#i+x@new.example"
        escaped = "o\\'b\\\\r&#i+x@new.example"
        after, _ = self._patch(
            _config(password="new-secret", admin_mail="old@new.example"), address
        )
        self.assertEqual(after, _config(password="new-secret", admin_mail=escaped))
        self.assertEqual(self._patch(after, address), (after, ""))


if __name__ == "__main__":
    unittest.main()
