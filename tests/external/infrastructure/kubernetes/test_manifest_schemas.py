"""The manifests of every role that translates are valid for the pinned Kubernetes.

The check is external: ``kubeconform`` fetches the schemas of the version that
``svc-k3s-member`` pins from raw.githubusercontent.com, and a new version may
have none there yet. ``build/kubeconform-cache`` keeps them for the next run.

Which variants translate is the matter of ``refusals.yml`` and its integration
test, which needs no network. This test only takes the variants it leaves.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes._render import PROJECT_ROOT, jobs
from tests.integration.infrastructure.kubernetes._translate import (
    REFUSALS,
    translated,
    variant_key,
)
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

KUBERNETES_VERSION = load_yaml(
    str(PROJECT_ROOT / "roles/svc-k3s-member" / ROLE_FILE_META_SERVICES)
)["member"]["version"]
SCHEMA_CACHE = PROJECT_ROOT / "build" / "kubeconform-cache"


class TestManifestSchemas(unittest.TestCase):
    def test_every_translated_variant_is_valid(self):
        binary = shutil.which("kubeconform")
        self.assertIsNotNone(binary, "run `make install-lint` for kubeconform")
        SCHEMA_CACHE.mkdir(parents=True, exist_ok=True)
        remaining = [job for job in jobs() if variant_key(job) not in REFUSALS]
        with tempfile.TemporaryDirectory() as scratch:
            for job, text, _ in translated(remaining):
                (Path(scratch) / f"{job[0]}-{job[1]}.yml").write_text(text)
            result = subprocess.run(
                [
                    binary,
                    "-strict",
                    "-summary",
                    "-kubernetes-version",
                    KUBERNETES_VERSION,
                    "-cache",
                    str(SCHEMA_CACHE),
                    scratch,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
