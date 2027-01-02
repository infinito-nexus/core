from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from utils.cache.files import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Mapping

DOCKER_STUB = Path(__file__).parent / "fixtures" / "imagetools-docker.sh"
IMAGES = "ghcr.io/acme/core"


def digest_of(reference: str) -> str:
    """
    Args:
        reference: image with its tag.

    Returns:
        The digest the stand-in serves for it.
    """
    return f"sha256:{hashlib.sha256(reference.encode()).hexdigest()}"


def run_image_script(
    base: Path,
    name: str,
    env: Mapping[str, str],
    *,
    refused: str = "",
    architectures: str = "amd64 arm64",
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """
    Args:
        base: empty folder of the test.
        name: file name of the script.
        env: variables of the script.
        refused: text that makes a docker call containing it fail.
        architectures: architectures every image of the registry serves.

    Returns:
        The finished process and every docker call in order.
    """
    bin_dir = base / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").symlink_to(DOCKER_STUB)
    log = base / "docker.log"
    log.touch()
    done = subprocess.run(
        ["bash", str(PROJECT_ROOT / "scripts" / "image" / name)],
        env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PYTHON": sys.executable,
            "GITHUB_REPOSITORY": "Acme/core",
            "STUB_LOG": str(log),
            "STUB_REFUSED": refused,
            "STUB_ARCHITECTURES": architectures,
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
    return done, calls
