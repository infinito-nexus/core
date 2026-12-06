from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.env.parser import parse_static_env

HELPER = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "migration.sh"
COMPAT = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "compat.sh"
DEFAULTS = PROJECT_ROOT / "default.env"
FIXTURES = Path(__file__).parent / "fixtures"
TAG = "v1.2.3"
OLD_LOADER = (
    'if [[ "${INFINITO_ENV_LOADED:-}" == "1" ]]; then return 0; fi\n'
    'touch "$(dirname "${BASH_SOURCE[0]}")/../../../.env"\n'
)
OBSERVING_LOADER = (
    'printf "%s|%s" "${INFINITO_DOMAIN-unset}" "${INFINITO_DISTRO-unset}"'
    ' >"$(dirname "${BASH_SOURCE[0]}")/../../../observed"\n'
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


def _copied_helper(root: str, source: str) -> Path:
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


def _observed(
    helper: Path, inherited: dict[str, str]
) -> tuple[subprocess.CompletedProcess[str], str]:
    """Args:
        helper: the migration.sh under test.
        inherited: environment the tree under test already loaded.

    Returns:
        The pass 1 run and ``INFINITO_DOMAIN|INFINITO_DISTRO`` as the
        baseline's loader saw them.
    """
    with tempfile.TemporaryDirectory() as tmp:
        baseline = Path(tmp) / "baseline"
        (baseline / "scripts" / "meta" / "env").mkdir(parents=True)
        (baseline / "scripts" / "meta" / "env" / "load.sh").write_text(
            OBSERVING_LOADER, encoding="utf-8"
        )
        result = subprocess.run(
            ["bash", str(FIXTURES / "pass1.sh"), str(helper)],
            env={
                **os.environ,
                **inherited,
                "PYTHON": sys.executable,
                "INFINITO_MIGRATION_BASELINE": TAG,
                "BASELINE_DIR": str(baseline),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        seen = baseline / "observed"
        return result, read_text(str(seen)) if seen.exists() else ""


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
            "PYTHON": sys.executable,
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
            helper = _copied_helper(root, read_text(str(HELPER)))
            (helper.parent / COMPAT.name).write_text("exit 3\n", encoding="utf-8")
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
            helper = _copied_helper(root, kept)
            result, _line, generated = _pass1(helper, OLD_LOADER, LOADED)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(generated)


class TestMigrationBaselineDefaults(unittest.TestCase):
    DEFAULT_DOMAIN = parse_static_env(DEFAULTS)["INFINITO_DOMAIN"]
    DEFAULT_DISTRO = parse_static_env(DEFAULTS)["INFINITO_DISTRO"]

    def test_a_default_of_the_tree_under_test_does_not_reach_the_baseline(
        self,
    ) -> None:
        result, seen = _observed(
            HELPER,
            {"INFINITO_DOMAIN": self.DEFAULT_DOMAIN, **LOADED},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.split("|")[0], "unset")

    def test_a_caller_pin_reaches_the_baseline(self) -> None:
        pin = f"pinned.{self.DEFAULT_DOMAIN}"
        result, seen = _observed(HELPER, {"INFINITO_DOMAIN": pin, **LOADED})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.split("|")[0], pin)

    def test_the_row_distro_reaches_the_baseline_even_at_its_default(self) -> None:
        result, seen = _observed(
            HELPER, {"INFINITO_DISTRO": self.DEFAULT_DISTRO, **LOADED}
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.split("|")[1], self.DEFAULT_DISTRO)

    def test_a_missing_default_env_fails_pass1(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            helper = _copied_helper(root, read_text(str(HELPER)))
            (Path(root) / DEFAULTS.name).unlink()
            result, seen = _observed(
                helper, {"INFINITO_DOMAIN": self.DEFAULT_DOMAIN, **LOADED}
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(seen, "")

    def test_negative_control_without_the_strip_the_default_leaks(self) -> None:
        source = read_text(str(HELPER))
        kept = source.replace("_migration_strip_defaults && cd", "cd")
        self.assertNotEqual(kept, source)
        with tempfile.TemporaryDirectory() as root:
            helper = _copied_helper(root, kept)
            result, seen = _observed(
                helper, {"INFINITO_DOMAIN": self.DEFAULT_DOMAIN, **LOADED}
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.split("|")[0], self.DEFAULT_DOMAIN)


if __name__ == "__main__":
    unittest.main()
