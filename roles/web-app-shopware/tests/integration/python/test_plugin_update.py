import subprocess
import unittest

from .test_admin_password_argv import INIT, SHELLS, _Stubbed


class TestPluginUpdate(_Stubbed, unittest.TestCase):
    def _console(self, shell: str) -> list[str]:
        """
        Args:
            shell: POSIX shell that sources the init script

        Returns:
            the bin/console commands of a start on an installed shop, in their order; the stub
            reports the same Shopware version for the image and for the recorded data
        """
        (self.root / "argv").unlink(missing_ok=True)
        subprocess.run(
            [
                shell,
                "-c",
                'cd() { command cd "$STUB_LOG"; }; mkdir() { :; }; . "$0"',
                str(INIT),
            ],
            env={**self.env, "STUB_DB_TABLES": "1"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        return [
            line.partition("bin/console ")[2].split()[0]
            for line in self._read("argv").splitlines()
            if "bin/console " in line
        ]

    def test_a_newer_plugin_updates_its_data_while_the_core_version_stays(self) -> None:
        for shell in SHELLS:
            with self.subTest(shell=shell):
                commands = self._console(shell)
                self.assertNotIn("system:update:finish", commands)
                self.assertEqual(
                    [
                        "plugin:refresh",
                        "plugin:update:all",
                        "database:migrate",
                        "database:migrate-destructive",
                    ],
                    [
                        command
                        for command in commands
                        if command.startswith(("plugin:", "database:"))
                    ],
                )


if __name__ == "__main__":
    unittest.main()
