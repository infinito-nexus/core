from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.env.parser import parse_static_env

from ._migration_helpers import (
    COMPAT,
    DEFAULTS,
    FIXTURES,
    HELPER,
    TAG,
    baseline_tree,
    copied_helper,
    pass1,
    released,
)

ORIGIN = "https://example.invalid/infinito-nexus/core.git"
GIT_ISOLATION = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "migration-test",
    "GIT_AUTHOR_EMAIL": "migration-test@example.invalid",
    "GIT_COMMITTER_NAME": "migration-test",
    "GIT_COMMITTER_EMAIL": "migration-test@example.invalid",
}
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
        return conf.read_text(encoding="utf-8")  # nocheck: cache-read -- tempdir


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
        baseline = baseline_tree(tmp, OBSERVING_LOADER)
        result = subprocess.run(
            ["bash", str(FIXTURES / "pass1.sh"), str(helper)],
            env={
                **os.environ,
                **inherited,
                "PYTHON": sys.executable,
                "INFINITO_MIGRATION_BASELINE": TAG,
                "BASELINE_DIR": str(baseline),
                "variant": "",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        seen = baseline / "observed"
        return result, read_text(str(seen)) if seen.exists() else ""


def _git_env() -> dict[str, str]:
    """Returns:
    the environment without the caller's GIT_* variables, which a commit
    hook sets to point git at the repository under commit.
    """
    kept = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**kept, **GIT_ISOLATION}


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_git_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _container_view(source: str) -> tuple[int, str, str]:
    """Args:
        source: the migration.sh text whose migration_checkout runs.

    Returns:
        the checkout's rc, ``origin`` URL, and the rc of ``git rev-parse``
        run inside it once the host repository's .git is out of reach, as in
        the deploy container that mounts only the checkout.
    """
    with tempfile.TemporaryDirectory() as raw:
        repo = Path(raw) / "repo"
        repo.mkdir()
        _git(repo, "init", "--quiet")
        (repo / "marker").write_text("baseline\n", encoding="utf-8")
        _git(repo, "add", "marker")
        _git(repo, "commit", "--quiet", "-m", "baseline")
        _git(repo, "tag", TAG)
        _git(repo, "remote", "add", "origin", ORIGIN)
        helper = repo / HELPER.relative_to(PROJECT_ROOT)
        helper.parent.mkdir(parents=True)
        helper.write_text(source, encoding="utf-8")
        result = subprocess.run(
            ["bash", str(FIXTURES / "checkout.sh"), str(helper)],
            env={
                **_git_env(),
                "INFINITO_MIGRATION_BASELINE": TAG,
                "RUNNER_TEMP": raw,
            },
            capture_output=True,
            text=True,
            check=True,
        )
        rc, _, out = result.stdout.strip().partition("|")
        if int(rc) != 0:
            return int(rc), "", -1
        origin = _git(Path(out), "remote", "get-url", "origin").stdout.strip()
        (repo / ".git").rename(Path(raw) / "unmounted")
        return int(rc), origin, _git(Path(out), "rev-parse", "HEAD").returncode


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

    def test_a_failed_clone_fails_the_checkout(self) -> None:
        rc, out, err = _checkout(have_tag=True, fail="clone")
        self.assertNotEqual(rc, 0)
        self.assertEqual(out, "")
        self.assertIn(f"cannot check out baseline {TAG}", err)

    def test_a_present_tag_yields_the_checkout_path(self) -> None:
        rc, out, _ = _checkout(have_tag=True, fail="none")
        self.assertEqual(rc, 0)
        self.assertTrue(out.endswith(f"/infinito-baseline-{TAG}"))

    def test_git_works_in_the_checkout_without_the_host_repository(self) -> None:
        rc, origin, rev_parse = _container_view(read_text(str(HELPER)))
        self.assertEqual(rc, 0)
        self.assertEqual(origin, ORIGIN)
        self.assertEqual(rev_parse, 0)

    def test_negative_control_a_linked_worktree_needs_the_host_repository(
        self,
    ) -> None:
        source = read_text(str(HELPER))
        linked = source.replace(
            'clone --quiet --depth=1 --branch "${tag}" "file://${_migration_root}" "${dir}"',
            'worktree add --detach "${dir}" "refs/tags/${tag}"',
        )
        self.assertNotEqual(linked, source)
        rc, _origin, rev_parse = _container_view(linked)
        self.assertEqual(rc, 0)
        self.assertNotEqual(rev_parse, 0)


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
        result, line, _generated = pass1(HELPER)
        self.assertEqual(result.returncode, 0, result.stderr)
        for fixup in fixups:
            self.assertIn(fixup, line)

    def test_the_summary_of_a_row_without_an_update_says_so(self) -> None:
        result, line, _generated = pass1(
            HELPER, inherited={"network": "ipv6"}, unserved=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("baseline left for pass 2: <>", result.stdout)
        self.assertIn("update test: 🚫 not run", line)
        self.assertIn(f"({TAG} cannot serve web-app-under-test on a 'ipv6' node)", line)

    def test_pass1_fails_when_the_compat_list_fails(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            helper = copied_helper(root, read_text(str(HELPER)))
            (helper.parent / COMPAT.name).write_text("exit 3\n", encoding="utf-8")
            result, line, _generated = pass1(helper)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(line, "")


class TestMissingRelease(unittest.TestCase):
    def _read(self, **env: str) -> None:
        with unittest.mock.patch.dict(os.environ, {"ACT": "", **env}):
            released("v0.0.0", Path("README.md"))

    def _event(self, fork: bool) -> str:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as event:
            json.dump({"repository": {"fork": fork}}, event)
        self.addCleanup(Path(event.name).unlink)
        return event.name

    def test_a_missing_tag_fails_in_ci(self) -> None:
        with self.assertRaisesRegex(AssertionError, r"v0\.0\.0 is not fetched"):
            self._read(GITHUB_ACTIONS="true", GITHUB_EVENT_PATH=self._event(False))

    def test_a_fork_and_a_work_tree_skip(self) -> None:
        for env in (
            {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_PATH": self._event(True)},
            {"GITHUB_ACTIONS": ""},
        ):
            with self.subTest(env=env), self.assertRaises(unittest.SkipTest):
                self._read(**env)


class TestMigrationBaselineEnv(unittest.TestCase):
    def test_a_baseline_loader_keyed_on_the_inherited_flag_generates_its_env(
        self,
    ) -> None:
        result, _line, generated = pass1(HELPER, OLD_LOADER, LOADED)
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
            helper = copied_helper(root, kept)
            result, _line, generated = pass1(helper, OLD_LOADER, LOADED)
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
            helper = copied_helper(root, read_text(str(HELPER)))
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
            helper = copied_helper(root, kept)
            result, seen = _observed(
                helper, {"INFINITO_DOMAIN": self.DEFAULT_DOMAIN, **LOADED}
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(seen.split("|")[0], self.DEFAULT_DOMAIN)
