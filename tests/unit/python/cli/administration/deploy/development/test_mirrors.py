# covers: cli/administration/deploy/development/mirrors.py
from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from cli.administration.deploy.development.mirrors import generate_ci_mirrors_file


class TestGenerateCiMirrorsFile(unittest.TestCase):
    @patch.dict(
        "os.environ",
        {
            "INFINITO_RUNNING_ON_GITHUB": "true",
            "GITHUB_REPOSITORY_OWNER": "kevinveenbirkenbach",
            "GITHUB_REPOSITORY": "kevinveenbirkenbach/infinito-nexus",
            "INFINITO_GHCR_MIRROR_PREFIX": "mirror",
            "INFINITO_GHCR_MIRROR_REPOSITORY": "",
        },
        clear=False,
    )
    def test_uses_container_python_from_env_with_fallback(self) -> None:
        compose = MagicMock()

        out = generate_ci_mirrors_file(compose, inventory_dir="/tmp/inventory")

        self.assertEqual(out, "/tmp/inventory/mirrors.yml")
        compose.exec.assert_called_once()

        called_cmd = compose.exec.call_args.args[0]
        self.assertEqual(called_cmd[0:2], ["bash", "-lc"])
        self.assertIn(
            '"${PYTHON:-python3}" -m cli.contributing.mirror.resolver', called_cmd[2]
        )
        self.assertNotIn("python3 -m cli.contributing.mirror.resolver", called_cmd[2])

    @patch.dict(
        "os.environ",
        {
            "INFINITO_RUNNING_ON_GITHUB": "true",
            "GITHUB_REPOSITORY_OWNER": "fork-owner",
            "GITHUB_REPOSITORY": "fork-owner/core",
            "INFINITO_GHCR_MIRROR_PREFIX": "mirror",
            "INFINITO_GHCR_MIRROR_REPOSITORY": "Upstream/Hub",
            "INFINITO_SRC_DIR": "/opt/src/infinito",
        },
        clear=True,
    )
    def test_the_mirror_repository_override_names_the_namespace(self) -> None:
        compose = MagicMock()

        generate_ci_mirrors_file(compose, inventory_dir="/inventory")

        script = compose.exec.call_args.args[0][2]
        self.assertIn("--ghcr-namespace upstream --ghcr-repository hub ", script)

    @patch.dict("os.environ", {}, clear=True)
    def test_raises_on_missing_required_env(self) -> None:
        compose = MagicMock()

        with self.assertRaises(RuntimeError):
            generate_ci_mirrors_file(compose, inventory_dir="/tmp/inventory")

        compose.exec.assert_not_called()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
