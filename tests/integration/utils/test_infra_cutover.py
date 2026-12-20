from __future__ import annotations

import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.administration.deploy.development.extra_mounts import write_mounts_override
from cli.administration.infra import __main__ as cli
from tests.utils.make_target import run_target
from utils.cache.evict import CACHES, FLOOR_KEY, IDLE_KEY, parse_size
from utils.cache.files import PROJECT_ROOT
from utils.env.handlers.infinito.cache import paths as cache_paths
from utils.env.handlers.infinito.cache.pin import ROOT_KEY as PIN_ROOT_KEY
from utils.env.parser import parse_static_env
from utils.infra import OWNER_NAME, ROOTS_KEY, RUNNER_CONTAINER_KEY

_unit = importlib.import_module("tests.unit.python.utils.test_infra_cutover")
_MOVED = _unit._MOVED
_derived_env = _unit._derived_env
_workspace_env = _unit._workspace_env


class TestHostReachesOnlyLoopbackPorts(unittest.TestCase):
    def test_host_sync_reaches_nexus_on_the_published_loopback_port(self) -> None:
        done, calls = run_target(
            "cache-host-sync",
            (),
            (),
            {
                "INFINITO_CACHE_HOST_SYNC": "pacman",
                "INFINITO_CACHE_SHARED_HOST_PATH": "/srv/shared",
                "INFINITO_CACHE_PACKAGE_REST_HOST": "127.0.0.1",
                "INFINITO_CACHE_PACKAGE_PORT": "8099",
                "INFINITO_APT_UBUNTU_MIRRORS": "mirror",
                "INFINITO_BIND_IP": "127.0.0.9",
            },
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        synced = (
            "python -m cli.meta.cache.host_sync --sync pacman --shared /srv/shared "
            "--nexus http://127.0.0.1:8099 --ubuntu-mirrors mirror"
        )
        self.assertEqual(calls, [synced])


_DOCKER_STUB = Path(__file__).parent / "fixtures" / "infra_cutover_docker.sh"
_RUNNER_START = 97
_GIB = 1024**3
_CI_FREE = 117 * _GIB


def _dotenv_budget() -> dict[str, str]:
    """Returns:
    The cache caps, the idle window and the disk floor ``make dotenv`` copies
    from default.env.
    """
    static = parse_static_env(PROJECT_ROOT / "default.env")
    keys = (*(spec.cap_key for spec in CACHES), IDLE_KEY, FLOOR_KEY)
    return {key: static[key] for key in keys}


class TestTheWorkspaceJobReachesTheRunnerStart(unittest.TestCase):
    def _attach(
        self, exported: dict[str, str], disk: Path, free: int
    ) -> tuple[int, list[str], str]:
        """Args:
            exported: the INFINITO_* variables the job passes into its
                container, whose ``make dotenv`` derives the rest.
            disk: stands in for the host filesystem; ``/mnt/cache``, the
                machine place and the generated roots override move below it.
            free: the free bytes the disk floor check measures.

        Returns:
            The exit status of ``python -m cli.administration.infra attach``,
            which ``make install-lint`` reaches through the test runner, every
            docker call it made, and its stderr. Only docker, the primary
            checkout and the pin steps are stubbed: docker fails the runner
            start with status 97, the primary checkout is this checkout, as in
            the job's plain clone, whatever worktree layout runs the test, and
            the pin steps, which test_infra_pin.py covers, touch no host pin.
        """
        moved = str(disk / "mnt" / "cache")
        job = {
            key: value.replace(str(_MOVED), moved) for key, value in exported.items()
        }
        _root, env = _derived_env(job)
        docker = disk / "bin" / "docker"
        docker.parent.mkdir()
        docker.symlink_to(_DOCKER_STUB)
        log = disk / "docker.log"
        log.touch()
        runner = {
            **_dotenv_budget(),
            **env,
            "INFINITO_CACHE_STACK": "true",
            "GITHUB_ACTIONS": "true",
            "INFINITO_IMAGE": "infinito-nexus-core/debian:ci",
            "INFINITO_GPU_COUNT": "0",
            ROOTS_KEY: "",
            RUNNER_CONTAINER_KEY: "infra-runner",
            "DOCKER_LOG": str(log),
            "PATH": f"{docker.parent}{os.pathsep}{os.environ['PATH']}",
        }
        with (
            tempfile.TemporaryFile("w+") as stderr,
            patch.dict(os.environ, runner),
            patch.object(cli, "PRIMARY", ["printf", "%s\n", str(PROJECT_ROOT)]),
            patch.object(cli, "machine", return_value=disk / "var" / "cache"),
            patch.object(
                cli,
                "write_mounts_override",
                side_effect=lambda _root, *args, **kwargs: write_mounts_override(
                    disk, *args, **kwargs
                ),
            ),
            patch("utils.infra.free_bytes", return_value=free),
            patch.object(cli, "_pin_prepare"),
            patch.object(cli, "_pin_apply"),
            patch("sys.stderr", stderr),
        ):
            try:
                code = cli.main(["attach"])
            except subprocess.CalledProcessError as exc:
                code = exc.returncode
            stderr.seek(0)
            calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
            return code, calls, stderr.read()

    def test_the_failing_job_now_passes_every_gate_up_to_the_runner_start(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            disk = Path(tmp)
            code, calls, _err = self._attach(_workspace_env(), disk, _CI_FREE)
            marked = (disk / "var" / "cache" / OWNER_NAME).is_file()
            prepared = (disk / "mnt" / "cache").is_dir()
        self.assertEqual(
            [code, calls[-1].split()[-3:], marked, prepared],
            [_RUNNER_START, ["up", "--detach", "--wait"], True, True],
        )
        self.assertIn("system df --format {{json .}}", calls)

    def test_a_disk_below_the_workspace_caps_and_floor_starts_nothing(self) -> None:
        budget = {**_dotenv_budget(), **_workspace_env()}
        needed = sum(parse_size(budget[spec.cap_key]) for spec in CACHES)
        needed += parse_size(budget[FLOOR_KEY])
        with tempfile.TemporaryDirectory() as tmp:
            disk = Path(tmp)
            code, calls, err = self._attach(_workspace_env(), disk, needed - _GIB)
            prepared = (disk / "mnt" / "cache").exists()
        self.assertEqual([code, prepared, needed], [2, False, 73 * _GIB])
        self.assertFalse([call for call in calls if " up " in f" {call} "])
        self.assertIn(FLOOR_KEY, err)

    def test_the_old_leg_pins_stop_the_job_where_the_ci_log_does(self) -> None:
        legs = {
            "INFINITO_CACHE_PACKAGE_HOST_PATH": f"{_MOVED}/package/data",
            "INFINITO_CACHE_REGISTRY_HOST_PATH": f"{_MOVED}/registry/mirror",
            "INFINITO_CACHE_REGISTRY_CA_HOST_PATH": f"{_MOVED}/registry/ca",
            PIN_ROOT_KEY: f"{_MOVED}/pin",
        }
        with tempfile.TemporaryDirectory() as tmp:
            disk = Path(tmp)
            with (
                patch.object(cache_paths, "machine", return_value=disk / "var"),
                self.assertRaises(SystemExit) as stopped,
            ):
                self._attach(legs, disk, _CI_FREE)
        self.assertEqual(str(stopped.exception).count("lies outside"), 3)


if __name__ == "__main__":
    unittest.main()
