from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-semaphore/files/python/prometheus_instances.py"
WS = "ws-0a1b2c3d-0000-4000-8000-00000000000a"
OTHER = "ws-0a1b2c3d-0000-4000-8000-00000000000b"
SERVICE = "prometheus"
RELOAD = ("c1", "wget", True, "http://127.0.0.1:9090/-/reload")


def _load():
    spec = spec_from_file_location("prometheus_instances", SCRIPT)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


instances = _load()


def content(host):
    return json.dumps(
        {"scrape_configs": [{"static_configs": [{"labels": {"instance": host}}]}]}
    )


def state(host, shared=True, workspace=WS):
    return {
        "workspace": workspace,
        "file": f"{workspace}__{host}.yml",
        "instance": host,
        "content": content(host) if shared else None,
    }


class Host:
    """A host whose one Prometheus container answers the selector of its mode.

    Args:
        fail: whether Prometheus refuses the new configuration.
        mode: the mode the container was deployed in.
        running: the ids of its running containers.
        hang: whether the exec never ends.
    """

    def __init__(self, fail=False, mode="compose", running=("c1",), hang=False):
        self.fail = fail
        self.selector = {
            "compose": f"name=^/{SERVICE}$",
            "swarm": f"label=com.docker.swarm.service.name={SERVICE}",
        }[mode]
        self.running = running
        self.hang = hang
        self.reloads = []

    def __call__(self, argv, **_kwargs):
        if argv[:2] == ["container", "ps"]:
            held = self.running if self.selector in argv else ()
            return subprocess.CompletedProcess(argv, 0, "\n".join(held), "")
        if argv[:2] != ["container", "exec"]:
            raise AssertionError(f"unexpected command {argv}")
        self.reloads.append((argv[2], argv[3], "--post-data=" in argv, argv[-1]))
        if self.hang:
            raise subprocess.TimeoutExpired(argv, 1)
        if self.fail:
            error = "wget: server returned error: HTTP/1.1 500 Internal Server Error"
            return subprocess.CompletedProcess(argv, 1, "", error)
        return subprocess.CompletedProcess(argv, 0, "", "")


def run(directory, desired, fail=False, mode="compose", host=None):
    host = host or Host(fail, mode)
    state_file = directory.parent / "state.json"
    state_file.write_text(json.dumps(desired), encoding="utf-8")
    out = io.StringIO()
    code = instances.main(
        [
            "apply",
            "--dir",
            str(directory),
            "--state",
            str(state_file),
            "--mode",
            mode,
            "--service",
            SERVICE,
            "--port",
            "9090",
        ],
        stdout=out,
        chown=lambda *_args: None,
        run=host,
    )
    return code, json.loads(out.getvalue() or "null"), host.reloads, state_file.exists()


class TestTheScrapeFile(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "instances"
        self.dir.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_a_new_target_is_written_private_and_reloads_once(self) -> None:
        code, outcome, reloads, staged = run(self.dir, state("target"))
        self.assertEqual(code, 0)
        self.assertEqual(outcome, {"changed": True, "kept": True, "reloaded": True})
        self.assertEqual(reloads, [RELOAD])
        written = self.dir / f"{WS}__target.yml"
        text = written.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        self.assertEqual(text, content("target"))
        self.assertEqual(written.stat().st_mode & 0o777, 0o640)
        self.assertFalse(staged)

    def test_a_second_apply_changes_nothing_and_does_not_reload(self) -> None:
        run(self.dir, state("target"))
        code, outcome, reloads, _ = run(self.dir, state("target"))
        self.assertEqual(
            (code, outcome["changed"], outcome["reloaded"], reloads),
            (0, False, False, []),
        )

    def test_a_host_that_stopped_sharing_loses_only_its_file(self) -> None:
        run(self.dir, state("target"))
        run(self.dir, state("other"))
        run(self.dir, state("target", workspace=OTHER))
        _, outcome, reloads, _ = run(self.dir, state("target", shared=False))
        self.assertEqual(outcome, {"changed": True, "kept": False, "reloaded": True})
        self.assertEqual(len(reloads), 1)
        self.assertEqual(
            sorted(path.name for path in self.dir.glob("*.yml")),
            [f"{WS}__other.yml", f"{OTHER}__target.yml"],
        )

    def test_the_token_a_killed_apply_staged_goes_with_the_next_run(self) -> None:
        staged = self.dir / f".{WS}__target.yml.tmp"
        for desired in (state("target", shared=False), state("target")):
            with self.subTest(shared=desired["content"] is not None):
                staged.write_text("t0ken", encoding="utf-8")
                self.assertEqual(run(self.dir, desired)[0], 0)
                self.assertFalse(staged.exists())

    def test_remove_of_an_unknown_host_changes_nothing(self) -> None:
        code, outcome, reloads, _ = run(self.dir, state("target", shared=False))
        self.assertEqual((code, outcome["changed"], reloads), (0, False, []))

    def test_a_failed_reload_is_retried_by_the_next_run(self) -> None:
        marker = self.dir / f".{WS}__target.yml{instances.RELOAD_MARKER}"
        code, _, reloads, _ = run(self.dir, state("target"), fail=True)
        self.assertEqual((code, len(reloads)), (1, 1))
        self.assertTrue(marker.exists())
        code, outcome, reloads, _ = run(self.dir, state("target"))
        self.assertEqual(code, 0)
        self.assertEqual(outcome, {"changed": False, "kept": True, "reloaded": True})
        self.assertEqual(len(reloads), 1)
        self.assertFalse(marker.exists())

    def test_apply_and_remove_reload_the_swarm_task_of_the_service(self) -> None:
        for desired in (state("target"), state("target", shared=False)):
            with self.subTest(shared=desired["content"] is not None):
                code, outcome, reloads, _ = run(self.dir, desired, mode="swarm")
                self.assertEqual((code, outcome["reloaded"]), (0, True))
                self.assertEqual(reloads, [RELOAD])

    def test_a_reload_that_reaches_no_single_container_fails_and_stays_pending(
        self,
    ) -> None:
        marker = self.dir / f".{WS}__target.yml{instances.RELOAD_MARKER}"
        for host, asked in (
            (Host(running=()), 0),
            (Host(running=("c1", "c2")), 0),
            (Host(mode="swarm"), 0),
            (Host(hang=True), 1),
        ):
            with self.subTest(running=host.running, hang=host.hang):
                code, outcome, reloads, _ = run(self.dir, state("target"), host=host)
                self.assertEqual((code, outcome, len(reloads)), (1, None, asked))
                self.assertTrue(marker.exists())

    def test_a_run_that_dies_after_the_change_reloads_on_the_next_run(self) -> None:
        marker = self.dir / f".{WS}__target.yml{instances.RELOAD_MARKER}"
        original = instances.reconcile

        def reconcile_then_die(*args):
            original(*args)
            raise KeyboardInterrupt

        for desired in (state("target"), state("target", shared=False)):
            with self.subTest(shared=desired["content"] is not None):
                with (
                    mock.patch.object(instances, "reconcile", reconcile_then_die),
                    self.assertRaises(KeyboardInterrupt),
                ):
                    run(self.dir, desired)
                self.assertTrue(marker.exists())
                code, outcome, reloads, _ = run(self.dir, desired)
                self.assertEqual(
                    (code, outcome["changed"], len(reloads)), (0, False, 1)
                )
                self.assertFalse(marker.exists())

    def test_another_hosts_failed_reload_never_reloads_an_identical_apply(self) -> None:
        run(self.dir, state("target"))
        run(self.dir, state("other"), fail=True)
        code, outcome, reloads, _ = run(self.dir, state("target"))
        self.assertEqual((code, outcome["reloaded"], reloads), (0, False, []))

    def test_a_file_of_another_workspace_in_the_state_is_refused(self) -> None:
        desired = {**state("target"), "file": f"{OTHER}__target.yml"}
        code, outcome, reloads, staged = run(self.dir, desired)
        self.assertEqual((code, outcome, reloads), (1, None, []))
        self.assertFalse(staged)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_the_outcome_names_no_credential(self) -> None:
        desired = {**state("target"), "content": '{"credentials": "t0ken"}'}
        _, outcome, _, _ = run(self.dir, desired)
        self.assertNotIn("t0ken", json.dumps(outcome))


if __name__ == "__main__":
    unittest.main()
