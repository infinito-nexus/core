from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = "svc-ai-ltengine"
DOCKERFILE = Path(PROJECT_ROOT) / "roles" / ROLE / "files" / "Dockerfile"
STUB = Path(__file__).parent / "fixtures" / "log_call.sh"


def _build_stage() -> list[tuple[str, str]]:
    """
    Returns:
        ``(INSTRUCTION, arguments)`` of the Dockerfile's ``build`` stage, its
        continuation lines joined.
    """
    stages: list[list[tuple[str, str]]] = []
    for line in re.sub(r"\\\n", " ", read_text(str(DOCKERFILE))).splitlines():
        keyword, _, arguments = line.strip().partition(" ")
        if keyword.upper() == "FROM":
            stages.append([(keyword.upper(), arguments.strip())])
        elif keyword and not keyword.startswith("#") and stages:
            stages[-1].append((keyword.upper(), arguments.strip()))
    (stage,) = [s for s in stages if s[0][1].split()[-2:] == ["AS", "build"]]
    return stage


def _cargo_argv(features: str) -> list[str]:
    """
    Args:
        features: the value the build passes as ``LTENGINE_FEATURES``.

    Returns:
        The arguments the build stage's cargo step hands to ``cargo``.
    """
    (step,) = [
        arguments
        for keyword, arguments in _build_stage()
        if keyword == "RUN" and arguments.startswith("cargo build")
    ]
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        log = Path(tmp) / "calls.log"
        for name in ("cargo", "install"):
            (bin_dir / name).symlink_to(STUB)
        result = subprocess.run(
            ["bash", "-c", step],
            cwd=tmp,
            env={
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(log),
                "LTENGINE_FEATURES": features,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stderr)
        written = log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    calls = written.splitlines()
    (cargo,) = [call.split()[1:] for call in calls if call.split()[0] == "cargo"]
    return cargo


class TestGpuBuild(unittest.TestCase):
    def test_the_cargo_build_takes_the_feature_only_when_the_gate_sets_one(
        self,
    ) -> None:
        self.assertEqual(_cargo_argv("cuda")[-2:], ["--features", "cuda"])
        self.assertNotIn(
            "--features",
            _cargo_argv(""),
            "an unconditional feature would link libcuda on a host without one",
        )


if __name__ == "__main__":
    unittest.main()
