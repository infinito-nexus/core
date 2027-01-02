from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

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
) -> tuple[subprocess.CompletedProcess[str], str, bool]:
    """Args:
        helper: the migration.sh under test.
        loader: the text of the baseline's scripts/meta/env/load.sh.
        inherited: environment the tree under test already loaded.
        gateless: hand pass 1 a baseline without the test-gating stage files.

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
            ["bash", str(FIXTURES / "pass1.sh"), str(helper)],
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


def stages_at(ref: str, root: Path) -> bool:
    """Args:
        ref: the git revision whose ``tasks/stages`` files to write.
        root: the checkout they land in.

    Returns:
        whether *ref* is available.
    """

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    listed = git("ls-tree", "--name-only", ref, "tasks/stages/")
    if listed.returncode != 0:
        return False
    (root / "tasks" / "stages").mkdir(parents=True)
    for path in listed.stdout.split():
        if path.endswith(".yml"):
            (root / path).write_text(
                git("show", f"{ref}:{path}").stdout, encoding="utf-8"
            )
    teardown(root, git("show", f"{ref}:{TEARDOWN.as_posix()}").stdout)
    node_teardown(root, git("show", f"{ref}:{NODE_TEARDOWN.as_posix()}").stdout)
    placed(root, SWARM_BENCH, git("show", f"{ref}:{SWARM_BENCH.as_posix()}").stdout)
    return True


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
