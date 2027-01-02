from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from cli.contributing.update.merge.github import run_gh
from cli.meta.ci.tested_tree.look_up import Push, look_up
from cli.meta.ci.tested_tree.rules import RefusedError
from utils.docker.registry import manifest_digest


def _outputs(push: Push) -> dict[str, str]:
    """Args:
        push: the push that moved main.

    Returns:
        ``run``, ``pull`` and ``images`` of the run to take over, or the
        ``reason`` why there is none.
    """
    try:
        found = look_up(run_gh, manifest_digest, push, datetime.now(UTC))
    except RefusedError as refused:
        return {"reason": str(refused)}
    except (
        OSError,
        subprocess.SubprocessError,
        LookupError,
        TypeError,
        ValueError,
    ) as error:
        return {"reason": f"GitHub gave no clear answer ({type(error).__name__})"}
    return {
        "run": found.url,
        "pull": str(found.pull),
        "images": " ".join(f"{name}@{value}" for name, value in found.digests.items()),
    }


def main(argv: list[str] | None = None) -> int:
    """
    Args:
        argv: see ``--help``. ``GH_TOKEN`` holds a token with reading rights,
            ``GITHUB_OUTPUT`` names the output file of the step.

    Returns:
        0, whether a run was found or not.
    """
    parser = argparse.ArgumentParser(
        description="Find the green pull request run that tested exactly the tree "
        "main moved to. Writes run, pull and images to the step output, or the "
        "reason why there is none."
    )
    parser.add_argument("--repository", required=True)
    parser.add_argument("--before", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--images", required=True)
    parser.add_argument("--distros", required=True, nargs="+")
    args = parser.parse_args(argv)
    outputs = _outputs(
        Push(
            args.repository, args.before, args.commit, args.images, tuple(args.distros)
        )
    )
    lines = [f"{name}={' '.join(value.split())}\n" for name, value in outputs.items()]
    print("".join(lines), end="")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as handle:
        handle.writelines(lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
