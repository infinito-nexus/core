# covers: roles/web-app-taiga/** utils/docker/healthcheck/**
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.docker.healthcheck.compose import build
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "web-app-taiga"
FAKE_CELERY = Path(__file__).parent / "fixtures" / "celery.sh"
CONTAINER = "0123456789ab"


def healthy(connected_worker: str) -> bool:
    """
    Args:
        connected_worker: the worker that answers over the broker, empty for none.

    Returns:
        Whether the check of the worker passes inside the container ``CONTAINER``.
    """
    declared = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))["async"]["healthcheck"]
    block = load_yaml_str(build("", declared, test=declared["test"]))["healthcheck"]
    form, command = block["test"]
    if form != "CMD-SHELL":
        raise AssertionError(f"{form} is no shell form")
    with tempfile.TemporaryDirectory() as directory:
        fake = Path(directory) / "celery"
        shutil.copy(FAKE_CELERY, fake)
        fake.chmod(0o755)
        return (
            subprocess.run(
                ["/bin/sh", "-c", command.replace("$$", "$")],
                env={
                    "PATH": f"{directory}{os.pathsep}{os.environ['PATH']}",
                    "HOSTNAME": CONTAINER,
                    "CONNECTED_WORKER": connected_worker,
                },
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )


class TestWorkerHealth(unittest.TestCase):
    def test_a_worker_that_answers_over_its_broker_is_healthy(self) -> None:
        self.assertTrue(healthy(f"celery@{CONTAINER}"))

    def test_a_worker_without_a_broker_is_not_healthy(self) -> None:
        self.assertFalse(healthy(""))

    def test_the_answer_of_another_worker_does_not_count(self) -> None:
        self.assertFalse(healthy("celery@ba9876543210"))


if __name__ == "__main__":
    unittest.main()
