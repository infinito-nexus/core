import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from utils.roles.custom import MANIFEST_FILE
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

from . import PROJECT_ROOT

SCRIPT_REL = Path("scripts/meta/resolve/diff/affected_roles.sh")
SCRIPT_PATH = PROJECT_ROOT / SCRIPT_REL
BASELINE_REL = Path("scripts/meta/resolve/baseline_remote.sh")
OFFICIAL_MODULE = "cli.meta.roles.applications.resolution.official"

ROLE_TASKS_MAIN_REL = f"roles/web-app-foo/{ROLE_FILE_TASKS_MAIN}"


def _manifest(entries: dict[str, str]) -> str:
    return "".join(
        f"{role}:\n"
        f"  url: https://example.org/{role}.git\n"
        f"  version: {version}\n"
        f"  commit: {'a' * 40}\n"
        f"  path: roles/{role}\n"
        for role, version in entries.items()
    )


BASE_MANIFEST = _manifest({"web-app-cst-alpha": "v1.0.0", "web-app-cst-beta": "v1.0.0"})


@unittest.skipUnless(shutil.which("git"), "git is required for this test")
class TestDiffAffectedRoles(unittest.TestCase):
    def _setup_repo(
        self,
        *,
        base_files: dict[str, str],
        feature_files: dict[str, str],
        fake_resolver_stdout: str = "",
        echo_seeds: bool = False,
    ) -> tuple[Path, dict[str, str]]:
        tmp = Path(tempfile.mkdtemp(prefix="affected-roles-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)

        repo = tmp / "work"
        bare = tmp / "remote.git"

        subprocess.run(
            ["git", "init", "--bare", "-q", "-b", "main", str(bare)],
            check=True,
        )

        repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        subprocess.run(
            ["git", "config", "user.email", "ci@example.com"],
            cwd=repo,
            check=True,
        )
        subprocess.run(["git", "config", "user.name", "ci"], cwd=repo, check=True)
        subprocess.run(
            ["git", "config", "commit.gpgsign", "false"], cwd=repo, check=True
        )
        subprocess.run(
            ["git", "remote", "add", "origin", str(bare)], cwd=repo, check=True
        )

        script_target = repo / SCRIPT_REL
        script_target.parent.mkdir(parents=True)
        shutil.copy2(SCRIPT_PATH, script_target)
        script_target.chmod(0o755)

        baseline_target = repo / BASELINE_REL
        shutil.copy2(PROJECT_ROOT / BASELINE_REL, baseline_target)
        baseline_target.chmod(0o755)

        for rel, content in base_files.items():
            dest = repo / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=repo, check=True)
        subprocess.run(["git", "push", "-q", "origin", "main"], cwd=repo, check=True)

        subprocess.run(["git", "checkout", "-q", "-b", "feature"], cwd=repo, check=True)
        for rel, content in feature_files.items():
            dest = repo / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "feature"], cwd=repo, check=True)

        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        fake_python = bin_dir / "python-fake-resolver"
        output = '"${*:4}"' if echo_seeds else shlex.quote(fake_resolver_stdout)
        fake_python.write_text(
            textwrap.dedent(
                f"""\
                #!/usr/bin/env bash
                if [[ "$2" == {OFFICIAL_MODULE} ]]; then
                    PYTHONPATH={shlex.quote(str(PROJECT_ROOT))} exec {shlex.quote(sys.executable)} "$@"
                fi
                printf '%s\\n' {output}
                """
            ),
            encoding="utf-8",
        )
        fake_python.chmod(0o755)

        env = os.environ.copy()
        env["PATH"] = f"{bin_dir}:{env['PATH']}"
        env["INFINITO_DISTRO"] = "test"
        env["PYTHON"] = str(fake_python)
        env.pop("BASH_ENV", None)
        env.pop("GITHUB_REPOSITORY", None)

        return repo, env

    def _run_script(self, repo: Path, env: dict[str, str]) -> str:
        script = repo / SCRIPT_REL
        result = subprocess.run(
            ["bash", str(script)],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    def test_md_outside_role_is_skipped_when_role_also_changed(self):
        repo, env = self._setup_repo(
            base_files={
                ROLE_TASKS_MAIN_REL: "- debug: msg=v1\n",
                "README.md": "v1\n",
            },
            feature_files={
                ROLE_TASKS_MAIN_REL: "- debug: msg=v2\n",
                "README.md": "v2\n",
                "docs/contributing/x.md": "doc\n",
            },
            fake_resolver_stdout="web-app-foo",
        )
        self.assertEqual(self._run_script(repo, env), "web-app-foo")

    def test_rst_outside_role_is_skipped_when_role_also_changed(self):
        repo, env = self._setup_repo(
            base_files={ROLE_TASKS_MAIN_REL: "- debug: msg=v1\n"},
            feature_files={
                ROLE_TASKS_MAIN_REL: "- debug: msg=v2\n",
                "docs/foo.rst": "doc\n",
            },
            fake_resolver_stdout="web-app-foo",
        )
        self.assertEqual(self._run_script(repo, env), "web-app-foo")

    def test_tests_outside_role_are_skipped_when_role_also_changed(self):
        repo, env = self._setup_repo(
            base_files={ROLE_TASKS_MAIN_REL: "- debug: msg=v1\n"},
            feature_files={
                ROLE_TASKS_MAIN_REL: "- debug: msg=v2\n",
                "tests/unit/python/roles/web-app-foo/test_x.py": "x = 1\n",
                "tests/integration/test_y.py": "y = 1\n",
            },
            fake_resolver_stdout="web-app-foo",
        )
        self.assertEqual(self._run_script(repo, env), "web-app-foo")

    def test_only_tests_outside_role_falls_back_to_all(self):
        repo, env = self._setup_repo(
            base_files={"tests/unit/test_z.py": "z = 1\n"},
            feature_files={"tests/unit/test_z.py": "z = 2\n"},
        )
        self.assertEqual(self._run_script(repo, env), "__ALL__")

    def test_only_a_role_test_seeds_its_role(self):
        repo, env = self._setup_repo(
            base_files={ROLE_TASKS_MAIN_REL: "- debug: msg=v1\n"},
            feature_files={
                "tests/unit/python/roles/web-app-foo/files/test_x.py": "x = 1\n",
                "tests/integration/roles/web-app-foo/test_y.py": "y = 1\n",
            },
            echo_seeds=True,
        )
        self.assertEqual(self._run_script(repo, env), "web-app-foo")

    def test_a_tests_roles_segment_without_a_role_is_skipped(self):
        repo, env = self._setup_repo(
            base_files={ROLE_TASKS_MAIN_REL: "- debug: msg=v1\n"},
            feature_files={
                "tests/unit/python/roles/web-app-foo/test_x.py": "x = 1\n",
                "tests/lint/ansible/roles/meta/test_y.py": "y = 1\n",
            },
            echo_seeds=True,
        )
        self.assertEqual(self._run_script(repo, env), "web-app-foo")

    def test_negative_control_a_test_of_no_role_still_falls_back_to_all(self):
        repo, env = self._setup_repo(
            base_files={ROLE_TASKS_MAIN_REL: "- debug: msg=v1\n"},
            feature_files={"tests/lint/ansible/roles/meta/test_y.py": "y = 1\n"},
            echo_seeds=True,
        )
        self.assertEqual(self._run_script(repo, env), "__ALL__")

    def test_non_md_outside_role_still_triggers_all(self):
        repo, env = self._setup_repo(
            base_files={ROLE_TASKS_MAIN_REL: "- debug: msg=v1\n"},
            feature_files={
                ROLE_TASKS_MAIN_REL: "- debug: msg=v2\n",
                "Makefile": "all:\n\t@true\n",
            },
        )
        self.assertEqual(self._run_script(repo, env), "__ALL__")

    def test_only_md_outside_role_falls_back_to_all(self):
        repo, env = self._setup_repo(
            base_files={"README.md": "v1\n"},
            feature_files={
                "README.md": "v2\n",
                "docs/x.md": "new\n",
            },
        )
        self.assertEqual(self._run_script(repo, env), "__ALL__")

    def test_only_role_changes_pass_through_resolver(self):
        repo, env = self._setup_repo(
            base_files={ROLE_TASKS_MAIN_REL: "- debug: msg=v1\n"},
            feature_files={
                ROLE_TASKS_MAIN_REL: "- debug: msg=v2\n",
            },
            fake_resolver_stdout="web-app-foo",
        )
        self.assertEqual(self._run_script(repo, env), "web-app-foo")

    def test_changed_official_entry_seeds_only_its_role(self):
        repo, env = self._setup_repo(
            base_files={MANIFEST_FILE: BASE_MANIFEST},
            feature_files={
                MANIFEST_FILE: _manifest(
                    {"web-app-cst-alpha": "v1.1.0", "web-app-cst-beta": "v1.0.0"}
                )
            },
            echo_seeds=True,
        )
        self.assertEqual(self._run_script(repo, env), "web-app-cst-alpha")

    def test_added_official_entry_seeds_beside_a_changed_role(self):
        repo, env = self._setup_repo(
            base_files={
                MANIFEST_FILE: BASE_MANIFEST,
                ROLE_TASKS_MAIN_REL: "- debug: msg=v1\n",
            },
            feature_files={
                MANIFEST_FILE: BASE_MANIFEST
                + _manifest({"web-app-cst-gamma": "v0.1.0"}),
                ROLE_TASKS_MAIN_REL: "- debug: msg=v2\n",
            },
            echo_seeds=True,
        )
        self.assertEqual(self._run_script(repo, env), "web-app-cst-gamma web-app-foo")

    def test_removed_official_entry_falls_back_to_all(self):
        repo, env = self._setup_repo(
            base_files={MANIFEST_FILE: BASE_MANIFEST},
            feature_files={MANIFEST_FILE: _manifest({"web-app-cst-alpha": "v1.1.0"})},
            echo_seeds=True,
        )
        self.assertEqual(self._run_script(repo, env), "__ALL__")

    def test_negative_control_manifest_change_without_entry_change_seeds_nothing(
        self,
    ):
        repo, env = self._setup_repo(
            base_files={MANIFEST_FILE: BASE_MANIFEST},
            feature_files={MANIFEST_FILE: "---\n" + BASE_MANIFEST},
            echo_seeds=True,
        )
        self.assertEqual(self._run_script(repo, env), "__ALL__")

    def test_negative_control_other_meta_file_still_triggers_all(self):
        repo, env = self._setup_repo(
            base_files={
                MANIFEST_FILE: BASE_MANIFEST,
                "meta/categories.yml": "a: 1\n",
            },
            feature_files={
                MANIFEST_FILE: _manifest(
                    {"web-app-cst-alpha": "v1.1.0", "web-app-cst-beta": "v1.0.0"}
                ),
                "meta/categories.yml": "a: 2\n",
            },
            echo_seeds=True,
        )
        self.assertEqual(self._run_script(repo, env), "__ALL__")


if __name__ == "__main__":
    unittest.main()
