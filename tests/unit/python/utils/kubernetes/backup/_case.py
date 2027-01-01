from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any


def workload(name: str, *claims: str) -> dict[str, Any]:
    """
    Args:
        name: the Deployment and its one container.
        claims: what the container mounts.
    """
    return {
        "metadata": {"name": name},
        "spec": {
            "template": {
                "spec": {
                    "containers": [
                        {"name": name, "volumeMounts": [{"name": c} for c in claims]}
                    ],
                    "volumes": [
                        {"name": c, "persistentVolumeClaim": {"claimName": c}}
                        for c in claims
                    ],
                }
            }
        },
    }


class ScratchCase(unittest.TestCase):
    """
    Attributes:
        scratch: an empty folder. New folders and files get the same rights
            whatever umask the caller has.
    """

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.umask, os.umask(0o022))
        self.scratch = Path(folder.name)
