"""The upgrade leg of a deploy: release checkout, volume, network and stack file snapshots."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

HELPER = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "utils" / "upgrade.sh"
ANONYMOUS = "0123456789abcdef" * 4

DOCKER = """\
#!/bin/sh
case "$1 $2" in
"exec "*) shift 2; exec "$@" ;;
"volume ls") printf '%s\\n' matomo_data @ANONYMOUS@ mariadb_data ;;
"volume inspect") shift 4; printf '%s 2026-12-07\\n' "$@" ;;
*) exit 9 ;;
esac
"""

SWARM_DOCKER = """\
#!/bin/sh
case "$1 $2" in
"exec "*) NODE="$2"; export NODE; shift 2; exec "$@" ;;
"volume ls") printf '%s\\n' "data_${NODE}" @ANONYMOUS@ ;;
"volume inspect") shift 4; printf '%s 2026-12-07\\n' "$@" ;;
"network ls") printf '%s\\n' 1a2b ;;
"network inspect") printf 'ingress 10.0.0.0/24 \\nlocal_%s 172.18.0.0/16 \\n' "${NODE}" ;;
*) exit 9 ;;
esac
"""

STACK_DOCKER = """\
#!/bin/sh
[ "$1" = exec ] && [ "$3" = sh ] && [ "$4" = -c ] || exit 9
NODE="$2"
exec sh -c "$(printf '%s' "$5" | sed "s|^cd / |cd ${FAKE_ROOT}/${NODE} |")"
"""

RELEASE_SCRIPT = 'echo "a line of the release script, which bash must not read"\n' * 40

COMMIT_SCRIPT = """\
set -euo pipefail
. "${HELPER}"
upgrade_run cat marker
echo "the commit script ran to its end"
"""


class UpgradeTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {
            "HOME": str(self.root),
            "PATH": f"{self.root / 'bin'}:/usr/bin:/bin",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "upgrade",
            "GIT_AUTHOR_EMAIL": "upgrade@example.invalid",
            "GIT_COMMITTER_NAME": "upgrade",
            "GIT_COMMITTER_EMAIL": "upgrade@example.invalid",
            "BASH_ENV": "",
        }
        self.origin = self.root / "origin"
        self._git(self.root, "init", "--quiet", "--initial-branch=main", "origin")
        self._git(self.origin, "config", "uploadpack.allowReachableSHA1InWant", "true")
        self.release = self._commit("release", RELEASE_SCRIPT)
        self._git(self.origin, "branch", "release")
        self.commit = self._commit("commit", COMMIT_SCRIPT)

    def _git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def _commit(self, marker: str, script: str) -> str:
        (self.origin / "marker").write_text(f"{marker}\n")
        (self.origin / "run.sh").write_text(script)
        self._git(self.origin, "add", "marker", "run.sh")
        self._git(self.origin, "commit", "--quiet", "-m", marker)
        return self._git(self.origin, "rev-parse", "HEAD")

    def _clone(self, *depth: str) -> Path:
        self._git(
            self.root, "clone", "--quiet", *depth, f"file://{self.origin}", "work"
        )
        return self.root / "work"

    def _upgrade(
        self, work: Path, ref: str, *command: str
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                "bash",
                "-c",
                '. "$1"; shift; upgrade_run "$@"',
                "_",
                str(HELPER),
                *command,
            ],
            cwd=work,
            env={**self.env, "INFINITO_UPGRADE_FROM": ref},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_command_runs_on_the_release_of_a_shallow_clone(self) -> None:
        work = self._clone("--depth=1")
        result = self._upgrade(work, self.release, "cat", "marker")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "release")
        self.assertEqual(self._git(work, "rev-parse", "HEAD"), self.commit)
        self.assertEqual(self._git(work, "status", "--porcelain"), "")

    def test_a_branch_of_a_full_clone_is_a_release_too(self) -> None:
        work = self._clone()
        result = self._upgrade(work, "release", "cat", "marker")
        self.assertEqual(result.stdout.splitlines()[-1], "release", result.stderr)
        self.assertEqual(self._git(work, "rev-parse", "HEAD"), self.commit)

    def test_a_failing_command_returns_its_code_after_the_commit_is_back(
        self,
    ) -> None:
        work = self._clone("--depth=1")
        result = self._upgrade(work, self.release, "sh", "-c", "exit 3")
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(self._git(work, "rev-parse", "HEAD"), self.commit)

    def test_a_changed_tracked_file_refuses_the_checkout(self) -> None:
        work = self._clone("--depth=1")
        (work / "marker").write_text("edited\n")
        result = self._upgrade(work, self.release, "cat", "marker")
        self.assertEqual(result.returncode, 1)
        self.assertIn("refuses a tree with changed tracked files", result.stderr)
        self.assertEqual(self._git(work, "rev-parse", "HEAD"), self.commit)
        self.assertIn("+edited", self._git(work, "diff", "--", "marker"))

    def test_the_script_that_checks_the_release_out_runs_its_own_lines_on(
        self,
    ) -> None:
        work = self._clone("--depth=1")
        result = subprocess.run(
            ["bash", "run.sh"],
            cwd=work,
            env={
                **self.env,
                "HELPER": str(HELPER),
                "INFINITO_UPGRADE_FROM": self.release,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines()[-2:],
            ["release", "the commit script ran to its end"],
        )

    def test_the_volume_snapshot_keeps_the_named_volumes_sorted(self) -> None:
        (self.root / "bin").mkdir()
        docker = self.root / "bin" / "docker"
        docker.write_text(DOCKER.replace("@ANONYMOUS@", ANONYMOUS))
        docker.chmod(0o755)
        result = subprocess.run(
            ["bash", "-c", '. "$1"; upgrade_volumes', "_", str(HELPER)],
            env={**self.env, "INFINITO_CONTAINER": "infinito"},
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(
            result.stdout.splitlines(),
            ["mariadb_data 2026-12-07", "matomo_data 2026-12-07"],
        )

    def _swarm(self, printer: str) -> list[str]:
        (self.root / "bin").mkdir()
        docker = self.root / "bin" / "docker"
        docker.write_text(SWARM_DOCKER.replace("@ANONYMOUS@", ANONYMOUS))
        docker.chmod(0o755)
        return subprocess.run(
            ["bash", "-c", f'set -euo pipefail; . "$1"; {printer}', "_", str(HELPER)],
            env={**self.env, "MGR": "node-c", "WRK1": "node-a", "WRK2": "node-b"},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()

    def test_the_swarm_volume_snapshot_names_the_node_of_every_volume(self) -> None:
        self.assertEqual(
            self._swarm("upgrade_swarm_volumes"),
            [
                "node-a data_node-a 2026-12-07",
                "node-b data_node-b 2026-12-07",
                "node-c data_node-c 2026-12-07",
            ],
        )

    def test_the_swarm_stack_snapshot_copies_each_nodes_stack_files_only(
        self,
    ) -> None:
        (self.root / "bin").mkdir()
        docker = self.root / "bin" / "docker"
        docker.write_text(STACK_DOCKER)
        docker.chmod(0o755)
        nodes = self.root / "nodes"
        for relative in (
            "node-c/opt/compose/matomo/compose.yml",
            "node-c/opt/compose/matomo/.env/env",
            "node-c/opt/compose/matomo/sub/compose.yml",
            "node-b/opt/compose/redis/compose.yml",
        ):
            (nodes / relative).parent.mkdir(parents=True, exist_ok=True)
            (nodes / relative).write_text(relative)
        (nodes / "node-a").mkdir()
        target = self.root / "stacks"
        subprocess.run(
            [
                "bash",
                "-c",
                'set -euo pipefail; . "$1"; upgrade_swarm_stack_files "$2"',
                "_",
                str(HELPER),
                str(target),
            ],
            env={
                **self.env,
                "FAKE_ROOT": str(nodes),
                "MGR": "node-c",
                "WRK1": "node-a",
                "WRK2": "node-b",
            },
            capture_output=True,
            text=True,
            check=True,
        )
        stacks = target / "node-c/opt/compose/matomo"
        self.assertEqual(
            sorted(entry.name for entry in stacks.iterdir()), ["compose.yml"]
        )
        self.assertTrue((target / "node-b/opt/compose/redis/compose.yml").is_file())
        self.assertEqual(list((target / "node-a").iterdir()), [])

    def test_the_swarm_network_listing_holds_every_node_in_order(self) -> None:
        self.assertEqual(
            self._swarm("upgrade_swarm_networks"),
            [
                "ingress 10.0.0.0/24 ",
                "local_node-c 172.18.0.0/16 ",
                "ingress 10.0.0.0/24 ",
                "local_node-a 172.18.0.0/16 ",
                "ingress 10.0.0.0/24 ",
                "local_node-b 172.18.0.0/16 ",
            ],
        )


if __name__ == "__main__":
    unittest.main()
