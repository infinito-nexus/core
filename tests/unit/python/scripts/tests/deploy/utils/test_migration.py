from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

HELPER = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "migration.sh"
COMPAT = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "compat.sh"
FIXTURES = Path(__file__).parent / "fixtures"
TAG = "v1.2.3"
OLD_LOADER = (
    'if [[ "${INFINITO_ENV_LOADED:-}" == "1" ]]; then return 0; fi\n'
    'touch "$(dirname "${BASH_SOURCE[0]}")/../../../.env"\n'
)
LOADED = {
    "INFINITO_ENV_LOADED": "1",  # nocheck: env-loader-internal-guard
    "INFINITO_ENV_LOADED_FILE": "/tree-under-test/.env",  # nocheck: env-loader-internal-guard
    "INFINITO_ENV_LOADED_MTIME": "1",  # nocheck: env-loader-internal-guard
    "INFINITO_ENV_LOADED_DISTRO": "debian",  # nocheck: env-loader-internal-guard
}


def _compat(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(COMPAT), *args],
        capture_output=True,
        text=True,
        check=True,
    )


def _apply_pacman_conf(content: str | None) -> str | None:
    with tempfile.TemporaryDirectory() as root:
        conf = Path(root) / "etc" / "pacman.conf"
        if content is not None:
            conf.parent.mkdir()
            conf.write_text(content, encoding="utf-8")
        _compat("apply", root)
        if not conf.exists():
            return None
        return conf.read_text(encoding="utf-8")  # nocheck: cache-read


def _pass1(
    helper: Path, loader: str = "", inherited: dict[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], str, bool]:
    """Args:
        helper: the migration.sh under test.
        loader: the text of the baseline's scripts/meta/env/load.sh.
        inherited: environment the tree under test already loaded.

    Returns:
        The pass 1 run, its step summary, and whether the baseline has a .env.
    """
    with tempfile.TemporaryDirectory() as tmp:
        baseline = Path(tmp) / "baseline"
        (baseline / "scripts" / "meta" / "env").mkdir(parents=True)
        (baseline / "scripts" / "meta" / "env" / "load.sh").write_text(
            loader, encoding="utf-8"
        )
        summary = Path(tmp) / "summary.md"
        env = {
            **os.environ,
            **(inherited or {}),
            "INFINITO_MIGRATION_BASELINE": TAG,
            "BASELINE_DIR": str(baseline),
            "GITHUB_STEP_SUMMARY": str(summary),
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
            summary.read_text(encoding="utf-8"),  # nocheck: cache-read
            generated,
        )


def _checkout(*, have_tag: bool, fail: str) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as runner_temp:
        env = {
            **os.environ,
            "PATH": f"{FIXTURES / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "INFINITO_MIGRATION_BASELINE": TAG,
            "RUNNER_TEMP": runner_temp,
            "HAVE_TAG": "true" if have_tag else "false",
            "FAIL": fail,
        }
        result = subprocess.run(
            ["bash", str(FIXTURES / "checkout.sh"), str(HELPER)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
    rc, _, out = result.stdout.strip().partition("|")
    return int(rc), out, result.stderr


class TestMigrationCheckout(unittest.TestCase):
    def test_a_failed_tag_fetch_fails_the_checkout(self) -> None:
        rc, out, err = _checkout(have_tag=False, fail="fetch")
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn(f"cannot fetch baseline tag {TAG}", err)

    def test_a_failed_worktree_add_fails_the_checkout(self) -> None:
        rc, out, err = _checkout(have_tag=True, fail="worktree")
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn(f"cannot check out baseline {TAG}", err)

    def test_a_present_tag_yields_the_checkout_path(self) -> None:
        rc, out, _ = _checkout(have_tag=True, fail="none")
        self.assertEqual(rc, 0)
        self.assertTrue(out.endswith(f"/infinito-baseline-{TAG}"))


class TestMigrationCompat(unittest.TestCase):
    SANDBOX_OFF = "[options]\nDisableSandbox\nDownloadUser = alpm\n"

    def test_download_user_is_dropped_where_the_sandbox_is_off(self) -> None:
        lines = _apply_pacman_conf(self.SANDBOX_OFF).splitlines()
        self.assertFalse([line for line in lines if line.startswith("DownloadUser")])
        self.assertIn("DisableSandbox", lines)

    def test_apply_is_idempotent(self) -> None:
        once = _apply_pacman_conf(self.SANDBOX_OFF)
        self.assertEqual(_apply_pacman_conf(once), once)

    def test_download_user_stays_where_the_sandbox_is_on(self) -> None:
        conf = "[options]\nDownloadUser = alpm\n"
        self.assertEqual(_apply_pacman_conf(conf), conf)

    def test_a_system_without_pacman_is_left_alone(self) -> None:
        self.assertIsNone(_apply_pacman_conf(None))

    def test_pass1_summary_names_every_compat_fixup(self) -> None:
        fixups = _compat("list").stdout.split()
        self.assertTrue(fixups)
        result, line, _generated = _pass1(HELPER)
        self.assertEqual(result.returncode, 0, result.stderr)
        for fixup in fixups:
            self.assertIn(fixup, line)

    def test_pass1_fails_when_the_compat_list_fails(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            utils = Path(root) / "scripts" / "tests" / "deploy" / "utils"
            utils.mkdir(parents=True)
            helper = utils / HELPER.name
            helper.write_text(read_text(str(HELPER)), encoding="utf-8")
            (utils / COMPAT.name).write_text("exit 3\n", encoding="utf-8")
            result, line, _generated = _pass1(helper)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(line, "")


class TestMigrationBaselineEnv(unittest.TestCase):
    def test_a_baseline_loader_keyed_on_the_inherited_flag_generates_its_env(
        self,
    ) -> None:
        result, _line, generated = _pass1(HELPER, OLD_LOADER, LOADED)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(generated)

    def test_negative_control_the_inherited_flag_skips_the_baseline_env(
        self,
    ) -> None:
        source = read_text(str(HELPER))
        kept = "\n".join(
            line
            for line in source.splitlines()
            if "unset INFINITO_ENV_LOADED" not in line
        )
        self.assertNotEqual(kept, source)
        with tempfile.TemporaryDirectory() as root:
            utils = Path(root) / "scripts" / "tests" / "deploy" / "utils"
            utils.mkdir(parents=True)
            helper = utils / HELPER.name
            helper.write_text(kept, encoding="utf-8")
            (utils / COMPAT.name).write_text(read_text(str(COMPAT)), encoding="utf-8")
            _result, _line, generated = _pass1(helper, OLD_LOADER, LOADED)
        self.assertFalse(generated)


if __name__ == "__main__":
    unittest.main()
