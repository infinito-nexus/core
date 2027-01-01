# covers: roles/svc-k8s-api/files/shell/kubectl.sh
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles" / "svc-k8s-api" / "files" / "shell" / "kubectl.sh"
KUBECTL = Path(__file__).with_name("fixtures") / "kubectl.sh"


class TestKubectl(unittest.TestCase):
    def test_kubectl_gets_the_access_file_and_its_arguments_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            installed = Path(folder).resolve() / "a folder"
            installed.mkdir()
            program = installed / "kubectl"
            program.write_text(read_text(str(KUBECTL)))
            script = Path(shutil.copy(SCRIPT, installed))
            program.chmod(0o755)
            script.chmod(0o755)
            command = Path(folder) / "kubectl"
            command.symlink_to(script)
            done = subprocess.run(
                [str(command), "exec", "a b", "--", "id"],
                env={**os.environ, "KUBECONFIG": "/root/other.yaml"},
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(done.stdout, f"{installed}/access.yaml|exec|a b|--|id|")
        self.assertEqual(done.returncode, 7)


if __name__ == "__main__":
    unittest.main()
