from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import NoReturn

from utils.cache.files import PROJECT_ROOT, read_text
from utils.env.runtime import detect_gha_act

HELPER = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "migration.sh"
STAGES = PROJECT_ROOT / "tasks" / "stages"
COMPAT = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "compat.sh"
DEFAULTS = PROJECT_ROOT / "default.env"
FIXTURES = Path(__file__).parent / "fixtures"
TEARDOWN = Path("cli/administration/deploy/development/down.py")
TEARDOWN_KEEP = '["down", "--remove-orphans"]'
TEARDOWN_DROP = '["down", "--remove-orphans", "-v"]'
NODE_TEARDOWN = Path("scripts/tests/deploy/ci/dedicated.sh")
SWARM_BENCH = Path("utils/tests/swarm/matrix.py")
TAG = "v1.2.3"


def copied_helper(root: str, source: str) -> Path:
    """Args:
        root: directory that stands in for the tree under test.
        source: the migration.sh text to place there.

    Returns:
        the copied helper, next to the real compat.sh, default.env and the
        Python packages that read it.
    """
    utils = Path(root) / "scripts" / "tests" / "deploy" / "utils"
    utils.mkdir(parents=True)
    helper = utils / HELPER.name
    helper.write_text(source, encoding="utf-8")
    (utils / COMPAT.name).write_text(read_text(str(COMPAT)), encoding="utf-8")
    (Path(root) / DEFAULTS.name).write_text(read_text(str(DEFAULTS)), encoding="utf-8")
    for package in ("cli", "utils"):
        (Path(root) / package).symlink_to(PROJECT_ROOT / package)
    return helper


def baseline_tree(tmp: str, loader: str, *, gateless: bool = False) -> Path:
    """Args:
        tmp: directory the stand-in checkout lands in.
        loader: the text of its scripts/meta/env/load.sh.
        gateless: leave out the stage files that gate the test roles.

    Returns:
        a stand-in baseline checkout carrying the stage files of the tree
        under test and a teardown that drops the stack volumes.
    """
    baseline = Path(tmp) / "baseline"
    (baseline / "scripts" / "meta" / "env").mkdir(parents=True)
    (baseline / "scripts" / "meta" / "env" / "load.sh").write_text(
        loader, encoding="utf-8"
    )
    if not gateless:
        stages_here(baseline)
    return baseline


def placed(root: Path, relative: Path, text: str) -> Path:
    """Args:
        root: the checkout the file lands in.
        relative: its path below the root.
        text: its source.

    Returns:
        the written file.
    """
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def teardown(root: Path, text: str) -> Path:
    """Args:
        root: the checkout the stand-in teardown module lands in.
        text: its source.

    Returns:
        the teardown module.
    """
    return placed(root, TEARDOWN, text)


def pass1(
    helper: Path,
    loader: str = "",
    inherited: dict[str, str] | None = None,
    *,
    gateless: bool = False,
    unserved: bool = False,
) -> tuple[subprocess.CompletedProcess[str], str, bool]:
    """Args:
        helper: the migration.sh under test.
        loader: the text of the baseline's scripts/meta/env/load.sh.
        inherited: environment the tree under test already loaded.
        gateless: hand pass 1 a baseline without the test-gating stage files.
        unserved: let the planner serve the row on no node of the baseline.

    Returns:
        The pass 1 run, its step summary, and whether the baseline has a .env.
    """
    with tempfile.TemporaryDirectory() as tmp:
        baseline = baseline_tree(tmp, loader, gateless=gateless)
        summary = Path(tmp) / "summary.md"
        env = {
            **os.environ,
            **(inherited or {}),
            "PYTHON": sys.executable,
            "INFINITO_MIGRATION_BASELINE": TAG,
            "BASELINE_DIR": str(baseline),
            "GITHUB_STEP_SUMMARY": str(summary),
            "variant": "",
        }
        result = subprocess.run(
            [
                "bash",
                str(FIXTURES / f"{'unserved' if unserved else 'pass1'}.sh"),
                str(helper),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        generated = (baseline / ".env").exists()
        if not summary.exists():
            return result, "", generated
        return (
            result,
            summary.read_text(encoding="utf-8"),  # nocheck: cache-read -- tempdir
            generated,
        )


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True, check=False
    )


def missing_release(ref: str) -> NoReturn:
    """Args:
        ref: a release tag the checkout does not hold.

    Raises:
        AssertionError: in a CI run of the project, whose tests check out
            every release tag.
        SkipTest: everywhere else; a fork holds no release tag of the project.
    """
    on_github, _on_act = detect_gha_act()
    if on_github:
        event = json.loads(read_text(os.environ["GITHUB_EVENT_PATH"]))
        if not event.get("repository", {}).get("fork"):
            raise AssertionError(f"{ref} is not fetched, so nothing reads that release")
    raise unittest.SkipTest(f"{ref} is not fetched")


def released(ref: str, path: Path) -> str | None:
    """Args:
        ref: the release tag to read from, see :func:`missing_release`.
        path: the file to read, relative to the repository root.

    Returns:
        the file at that release, None when the release has no such file.
    """
    if _git("rev-parse", "-q", "--verify", f"refs/tags/{ref}^{{commit}}").returncode:
        missing_release(ref)
    shown = _git("show", f"{ref}:{path.as_posix()}")
    return shown.stdout if shown.returncode == 0 else None


def release_file(ref: str, path: Path) -> str:
    """Args:
        ref: the release tag to read from, see :func:`missing_release`.
        path: a file of that release, relative to the repository root.

    Returns:
        the file at that release.
    """
    text = released(ref, path)
    if text is None:
        raise AssertionError(f"{ref} has no {path}")
    return text


def stages_at(ref: str, root: Path) -> None:
    """Args:
    ref: the release tag whose ``tasks/stages`` files to write, see
        :func:`missing_release`.
    root: the checkout they land in, beside the teardown, the deploy
        script and the swarm bench of that release.
    """
    for path in (TEARDOWN, NODE_TEARDOWN, SWARM_BENCH):
        placed(root, path, release_file(ref, path))
    listed = _git("ls-tree", "--name-only", ref, "tasks/stages/").stdout.split()
    for path in (Path(name) for name in listed if name.endswith(".yml")):
        placed(root, path, release_file(ref, path))


def node_teardown(root: Path, text: str) -> Path:
    """Args:
        root: the checkout the stand-in deploy script with the node teardown lands in.
        text: its source.

    Returns:
        the deploy script.
    """
    return placed(root, NODE_TEARDOWN, text)


def stages_here(root: Path) -> None:
    """Args:
    root: the checkout the working tree's ``tasks/stages`` files, a
        stand-in teardown that drops the stack volumes, a stand-in
        deploy script whose cleanup trap removes the node and a
        stand-in swarm bench land in.
    """
    (root / "tasks" / "stages").mkdir(parents=True)
    for stage in STAGES.glob("*.yml"):
        (root / "tasks" / "stages" / stage.name).write_text(
            read_text(str(stage)), encoding="utf-8"
        )
    teardown(root, f"compose.run({TEARDOWN_DROP})\n")
    node_teardown(root, read_text(str(FIXTURES / "node" / "teardown.sh")))
    placed(root, SWARM_BENCH, read_text(str(FIXTURES / "swarm" / "_matrix.py")))


def checkout_fixups(root: Path, compat: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(compat), "checkout", str(root)],
        capture_output=True,
        text=True,
        check=False,
    )


def patched_compat(raw: str, text: str) -> tuple[Path, Path]:
    """Args:
        raw: the scratch directory both land in.
        text: the source of the patched compat.sh.

    Returns:
        an empty stand-in baseline checkout and the patched compat.sh.
    """
    root = Path(raw) / "baseline"
    root.mkdir()
    compat = Path(raw) / COMPAT.name
    compat.write_text(text, encoding="utf-8")
    return root, compat


def reread(path: Path) -> str:
    return path.read_text(encoding="utf-8")  # nocheck: cache-read -- rewritten tempdir
