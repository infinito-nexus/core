from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from cli.meta.env.__main__ import HOST_OWNED_KEY
from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "act" / "workflow.sh"
RESOLVER = PROJECT_ROOT / "scripts" / "meta" / "resolve" / "image" / "service_ref.sh"
FIXTURES = Path(__file__).parent / "fixtures"
DB_ENV = "INFINITO_VULNERABILITY_DB_HOST_PATH"
HOST_OWNED = f"{HOST_OWNED_KEY}=true"
EXTRA_VARS = json.dumps(
    {
        "applications": {
            "web-app-erpnext": {"services": {"erpnext": {"server_scripts": True}}},
            "web-app-cst-demo": {"billing": {"bank": "Verify Bank, IBAN DE00 0000"}},
        }
    }
)


@functools.cache
def upstream_ref() -> str:
    """
    Returns:
        The act runner image ``make dotenv`` writes to ``ACT_PLATFORM_IMAGE``.
    """
    return subprocess.run(
        ["bash", str(RESOLVER), "svc-runner", "act-runner", "upstream"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def scratch_script(tmp: Path, custom_role: bool) -> Path:
    """
    Args:
        tmp: scratch directory of the run.
        custom_role: build a scratch checkout that holds a pulled
            ``roles/web-app-cst-*`` role instead of using this repository.

    Returns:
        The ``workflow.sh`` the run invokes.
    """
    if not custom_role:
        return SCRIPT
    root = tmp / "repo"
    (root / "roles" / "web-app-cst-demo").mkdir(parents=True)
    (root / ".github" / "workflows").mkdir(parents=True)
    script = root / "scripts" / "tests" / "deploy" / "act" / "workflow.sh"
    script.parent.parent.mkdir(parents=True)
    script.parent.symlink_to(SCRIPT.parent)
    return script


def stub_env(tmp: Path, act_env: str, act_bind: str | None) -> dict[str, str]:
    """
    Args:
        tmp: scratch directory holding the ``act`` and ``docker`` stubs.
        act_env: value of ``ACT_ENV``.
        act_bind: value of ``ACT_BIND``, or None to leave it unset.

    Returns:
        The wrapper's environment: no mirror, a tagged mirror and working
        pulls for the docker stub, and scratch logs for both stubs.
    """
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("BASH_ENV", DB_ENV, "ACT_CONTAINER_OPTIONS", "ACT_BIND")
    }
    if act_bind is not None:
        env["ACT_BIND"] = act_bind
    workflow = tmp / "call-test-deploy.yml"
    workflow.write_text("on: workflow_dispatch\njobs: {}\n")
    env.update(
        PATH=f"{tmp}{os.pathsep}{os.environ['PATH']}",
        STUB_LOG=str(tmp / "act.argv"),
        EVENT_LOG=str(tmp / "events"),
        DOCKER_MIRROR_TAGGED="true",
        DOCKER_PULL_OK="true",
        INFINITO_GHCR_MIRROR="false",
        INFINITO_GHCR_MIRROR_REPOSITORY="infinito-nexus/core",
        ACT_WORKFLOW=str(workflow),
        ACT_ENV=act_env,
        ACT_ACTION_CACHE_PATH=str(tmp / "actcache"),
        INFINITO_CONTAINER="infinito-test",
        ACT_PLATFORM_IMAGE=upstream_ref(),
    )
    return env


def run_act(
    db_host_path: str | None,
    act_env: str = "",
    *,
    act_bind: str | None = None,
    custom_role: bool = False,
    overrides: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess, list[str], Path, bool]:
    """
    Args:
        db_host_path: value of ``INFINITO_VULNERABILITY_DB_HOST_PATH`` below a
            scratch directory, or None to leave it unset.
        act_env: value of ``ACT_ENV``.
        act_bind: value of ``ACT_BIND``, or None to leave it unset.
        custom_role: run the wrapper from a scratch checkout that holds a
            pulled ``roles/web-app-cst-*`` role instead of this repository.
        overrides: environment entries that replace the ``stub_env`` ones,
            or None to keep them.

    Returns:
        The finished process, the argv act received (one list item per
        argument), the shared database directory the run was given, and
        whether it existed afterwards.
    """
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        script = scratch_script(tmp, custom_role)
        shutil.copy(FIXTURES / "act.sh", tmp / "act")
        shutil.copy(FIXTURES / "docker.sh", tmp / "docker")
        env = stub_env(tmp, act_env, act_bind)
        env.update(overrides or {})
        log = Path(env["STUB_LOG"])
        log.touch()
        Path(env["EVENT_LOG"]).touch()
        shared = tmp / "cache" / (db_host_path or "unset")
        if db_host_path is not None:
            env[DB_ENV] = str(shared)
        done = subprocess.run(
            ["bash", str(script)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        argv = log.read_text().split("\0")[:-1]  # nocheck: cache-read  stub argv log
        return done, argv, shared, shared.is_dir()


def act_argv(act_env: str) -> list[str]:
    """Run the act wrapper and return the argv the stub got.

    Args:
        act_env: value of ``ACT_ENV``.

    Returns:
        The arguments the stub received, one list item per argument.
    """
    done, argv, _shared, _created = run_act("vulnerability-db", act_env)
    done.check_returncode()
    return argv


def option(argv: list[str], flag: str) -> list[str]:
    return [argv[index + 1] for index, value in enumerate(argv[:-1]) if value == flag]


def env_items(argv: list[str]) -> list[str]:
    """Collect the ``ACT_ENV`` values passed behind each ``--env`` flag.

    Args:
        argv: arguments the act stub received.

    Returns:
        Every ``--env`` value in order, without the wrapper's own
        ``INFINITO_VULNERABILITY_DB_HOST_PATH`` and host-owned ``.env`` pins.
    """
    return [
        value
        for value in option(argv, "--env")
        if not value.startswith(f"{DB_ENV}=") and value != HOST_OWNED
    ]


class TestVulnerabilityDatabaseBind(unittest.TestCase):
    def test_the_shared_databases_sit_at_the_host_path_in_the_job_container(
        self,
    ) -> None:
        done, argv, shared, _created = run_act("vulnerability-db")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(
            f"--volume {shared}:{shared}", option(argv, "--container-options")[0]
        )

    def test_the_job_steps_receive_the_host_path(self) -> None:
        _done, argv, shared, _created = run_act("vulnerability-db")
        self.assertIn(f"{DB_ENV}={shared}", option(argv, "--env"))

    def test_the_directory_exists_before_act_binds_it(self) -> None:
        _done, _argv, _shared, created = run_act("vulnerability-db")
        self.assertTrue(created)

    def test_the_job_container_keeps_the_host_daemon_socket(self) -> None:
        _done, argv, _shared, _created = run_act("vulnerability-db")
        self.assertNotIn("--container-daemon-socket", argv)

    def test_the_default_options_survive(self) -> None:
        _done, argv, _shared, _created = run_act("vulnerability-db")
        self.assertTrue(
            option(argv, "--container-options")[0].startswith(
                "--privileged --label infinito.worktree=infinito-test "
            )
        )

    def test_an_unset_host_path_starts_no_act_run(self) -> None:
        done, argv, _shared, created = run_act(None)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual((argv, created), ([], False))


class TestActWorkflowEnv(unittest.TestCase):
    def test_json_with_spaces_reaches_act_as_one_env_item(self) -> None:
        items = env_items(
            act_argv(
                "INFINITO_DEPLOY_MODE=swarm; "
                f"INFINITO_INVENTORY_EXTRA_VARS={EXTRA_VARS}; "
                "disable=matomo"
            )
        )
        self.assertEqual(
            items,
            [
                "INFINITO_DEPLOY_MODE=swarm",
                f"INFINITO_INVENTORY_EXTRA_VARS={EXTRA_VARS}",
                "disable=matomo",
            ],
        )

    def test_an_empty_value_still_passes_as_its_own_item(self) -> None:
        items = env_items(act_argv("INFINITO_INVENTORY_EXTRA_VARS=; disable=css"))
        self.assertEqual(items, ["INFINITO_INVENTORY_EXTRA_VARS=", "disable=css"])


class TestBoundCheckoutKeepsTheHostDotenv(unittest.TestCase):
    def test_an_explicit_bind_keeps_the_host_dotenv(self) -> None:
        done, argv, _shared, _created = run_act("vulnerability-db", act_bind="true")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--bind", argv)
        self.assertIn(HOST_OWNED, option(argv, "--env"))

    def test_a_bind_for_pulled_custom_roles_keeps_the_host_dotenv(self) -> None:
        done, argv, _shared, _created = run_act("vulnerability-db", custom_role=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--bind", argv)
        self.assertIn(HOST_OWNED, option(argv, "--env"))

    def test_the_marker_travels_only_with_the_bind(self) -> None:
        done, argv, _shared, _created = run_act("vulnerability-db", act_bind="false")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual("--bind" in argv, HOST_OWNED in option(argv, "--env"))


def mirrored_run(
    ghcr_mirror: bool, *, mirror_untagged: bool = False, pull_fails: bool = False
) -> tuple[subprocess.CompletedProcess, list[str], list[str]]:
    """
    Args:
        ghcr_mirror: value of ``INFINITO_GHCR_MIRROR``.
        mirror_untagged: the GHCR mirror lacks the runner image tag.
        pull_fails: ``docker pull`` fails.

    Returns:
        The finished process, the argv act received, and the docker and act
        calls in order (``docker <args>`` or ``act``).
    """
    with tempfile.TemporaryDirectory() as tmp:
        events = Path(tmp) / "events"
        done, argv, _shared, _created = run_act(
            "vulnerability-db",
            overrides={
                "EVENT_LOG": str(events),
                "INFINITO_GHCR_MIRROR": str(ghcr_mirror).lower(),
                "DOCKER_MIRROR_TAGGED": str(not mirror_untagged).lower(),
                "DOCKER_PULL_OK": str(not pull_fails).lower(),
            },
        )
        calls = events.read_text()  # nocheck: cache-read  stub event log
        return done, argv, calls.splitlines()


def pulls(events: list[str]) -> list[str]:
    return [line.split()[2] for line in events if line.startswith("docker pull ")]


class TestPlatformImageFromTheGhcrMirror(unittest.TestCase):
    def test_the_mirror_copy_is_tagged_as_the_platform_image_before_act_starts(
        self,
    ) -> None:
        done, _argv, events = mirrored_run(True)
        self.assertEqual(done.returncode, 0, done.stderr)
        [pulled] = pulls(events)
        self.assertNotEqual(pulled, upstream_ref())
        tag = f"docker tag {pulled} {upstream_ref()}"
        self.assertLess(events.index(tag), events.index("act"))

    def test_an_untagged_mirror_leaves_the_upstream_pull_to_act(self) -> None:
        done, argv, events = mirrored_run(True, mirror_untagged=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(pulls(events), [])
        self.assertIn(f"ubuntu-latest={upstream_ref()}", option(argv, "-P"))

    def test_a_failed_mirror_pull_still_starts_act_on_upstream(self) -> None:
        done, argv, events = mirrored_run(True, pull_fails=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(any(line.startswith("docker tag ") for line in events))
        self.assertIn(f"ubuntu-latest={upstream_ref()}", option(argv, "-P"))

    def test_mirror_off_keeps_docker_untouched(self) -> None:
        done, _argv, events = mirrored_run(False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(events, ["act"])


if __name__ == "__main__":
    unittest.main()
