import os
import subprocess
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT

GH_PRELUDE = """\
#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" != "api" ]]; then
    echo "Unsupported gh invocation: $*" >&2
    exit 1
fi
"""


def run_with_fake_gh(
    temp_dir: Path,
    script_path: Path,
    gh_body: str,
    env_overrides: dict[str, str],
    *,
    check: bool,
) -> subprocess.CompletedProcess:
    """
    Args:
        temp_dir: Scratch directory; the fake `gh` is written into it.
        script_path: The bash script under test.
        gh_body: Bash that answers an `api` call, after GH_PRELUDE.
        env_overrides: Environment on top of the caller's, a test token and
            the repository.
        check: Raise when the script exits non-zero.

    Returns:
        The finished script with its captured text output.
    """
    fake_gh = temp_dir / "gh"
    fake_gh.write_text(GH_PRELUDE + gh_body, encoding="utf-8")
    fake_gh.chmod(0o755)

    env = os.environ.copy()
    env.update(
        {
            "GH_TOKEN": "test-token",
            "REPOSITORY": "kevinveenbirkenbach/infinito-nexus",
            "PATH": f"{temp_dir}:{env['PATH']}",
            **env_overrides,
        }
    )
    return subprocess.run(
        ["bash", str(script_path)],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=check,
    )


def logged_lines(path: Path) -> list[str]:
    """
    Args:
        path: The log file; it may not exist.

    Returns:
        The stripped non-blank lines, empty when the file is missing.
    """
    if not path.exists():
        return []
    return [line.strip() for line in read_text(str(path)).splitlines() if line.strip()]
