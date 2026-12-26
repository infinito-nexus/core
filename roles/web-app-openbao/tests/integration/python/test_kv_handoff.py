from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any

from . import PROJECT_ROOT

DESTRUCTOR = PROJECT_ROOT / "tasks" / "stages" / "03_destructor.yml"
KV = PROJECT_ROOT / "roles" / "web-app-openbao" / "tasks" / "utils" / "kv.yml"
GUARD = "🛑 Fail on OpenBao keys handed off to an OpenBao run this play never made"
MOUNT = "platform"
PATH = "provision/cloudflare-zones"
DATA = {
    "cloudflare_zones_token": "zone-token-4f1c",
    "cloudflare_zones_account_id": "account-9b2e",
}
CALLS = [f"read {MOUNT} {PATH}", f"write {MOUNT} {PATH}"]
ONE_HOST = {"web-app-openbao": ["bao"], "web-app-semaphore": ["bao"]}
TWO_HOSTS = {"web-app-openbao": ["bao"], "web-app-semaphore": ["app"]}
SWARM_TASK = "openbao_openbao.1.k3x9"
VVV_WITH_MODULE_ARGS = {"ANSIBLE_VERBOSITY": "3", "ANSIBLE_INJECT_INVOCATION": "1"}
FIXTURES = Path(__file__).parent / "fixtures"
STUBS = {
    "container": FIXTURES / "container.sh",
    "resolve-container-id": FIXTURES / "resolve-container-id.sh",
}


def _playbook() -> str:
    beside = Path(sys.executable).parent / "ansible-playbook"
    return str(beside) if beside.is_file() else shutil.which("ansible-playbook") or ""


KV_VARS = {
    "openbao_kv_state": "present",
    "openbao_kv_mount": MOUNT,
    "openbao_kv_path": PATH,
    "openbao_kv_data": "{{ handoff_data }}",
}


def _include(tasks_from: str) -> dict:
    return {
        "name": f"Run {tasks_from}",
        "ansible.builtin.include_role": {
            "name": "web-app-openbao",
            "tasks_from": tasks_from,
        },
        "vars": KV_VARS,
    }


def _include_by_path() -> dict:
    return {
        "name": "Run kv.yml by its path the way web-app-proxmox and svc-virt-incus do",
        "ansible.builtin.include_tasks": str(KV),
        "vars": KV_VARS,
    }


def _openbao_up(workdir: Path) -> dict:
    return {
        "name": "Start the OpenBao container",
        "ansible.builtin.file": {"path": str(workdir / "up"), "state": "touch"},
    }


def _preload(closure: list[str]) -> dict:
    return {
        "name": "Scope the preload the way sys-service-loader does",
        "ansible.builtin.set_fact": {"_preload_closure": closure},
    }


def _flush() -> dict:
    return {
        "name": "Write the queue the way 01_init does",
        "ansible.builtin.include_role": {
            "name": "web-app-openbao",
            "tasks_from": "utils/kv_handoff_flush.yml",
        },
    }


def _include_per_host() -> dict:
    return {
        **_include("utils/kv_handoff.yml"),
        "vars": {
            **KV_VARS,
            "openbao_kv_data": "{{ handoff_by_host[inventory_hostname] }}",
        },
    }


def _flush_on_openbao() -> dict:
    return {**_flush(), "when": "'web-app-openbao' in group_names"}


def _report(workdir: Path, name: str) -> dict:
    return {
        "name": f"Report the queue as {name}",
        "ansible.builtin.copy": {
            "content": "{{ openbao_kv_handoff | default(None) | to_json }}",
            "dest": str(workdir / f"{name}.json"),
            "mode": "0644",
        },
    }


def _guard() -> list[dict]:
    tasks = [
        task for task in load_yaml_any(str(DESTRUCTOR)) if task.get("name") == GUARD
    ]
    if len(tasks) != 1:
        raise AssertionError(f"{DESTRUCTOR} lost {GUARD!r}")
    return tasks


def _inventory(groups: dict[str, list[str]]) -> dict:
    host = {
        "ansible_connection": "local",
        "ansible_python_interpreter": sys.executable,
    }
    return {
        "all": {
            "children": {
                group: {"hosts": dict.fromkeys(names, host)}
                for group, names in groups.items()
            }
        }
    }


def _stage(workdir: Path, groups: dict[str, list[str]], stubs: dict[str, Path]) -> Path:
    """
    Args:
        workdir: an empty directory to stage in.
        groups: the inventory groups and their hosts.
        stubs: the commands to stub, mapped to the fixture each one runs.

    Returns:
        The directory holding the stubs, to put on PATH.
    """
    stub_bin = workdir / "bin"
    stub_bin.mkdir()
    for name, fixture in stubs.items():
        (stub_bin / name).symlink_to(fixture)
    (workdir / "roles").symlink_to(PROJECT_ROOT / "roles")
    dump_yaml(workdir / "inventory.yml", _inventory(groups))
    return stub_bin


def _run(
    workdir: Path,
    tasks: list[dict],
    *,
    groups: dict[str, list[str]] = ONE_HOST,
    whitelist: list[str] | None = None,
    limit: str | None = None,
    swarm: bool = False,
    extra: dict | None = None,
) -> subprocess.CompletedProcess[str]:
    """Args:
        workdir: an empty directory for the inventory, the play, the stubs and their log.
        tasks: the play's tasks.
        groups: the inventory groups and their hosts.
        whitelist: the deployment's APPLICATIONS_WHITELIST, none when omitted.
        limit: the ``--limit`` of the run, none when omitted.
        swarm: run in swarm mode, where only the task container ``SWARM_TASK`` exists.
        extra: further extra vars of the run.

    Returns:
        The finished ansible-playbook process.
    """
    stub_bin = _stage(workdir, groups, STUBS)
    mode = {
        "DEPLOYMENT_MODE": "swarm" if swarm else "compose",
        "BIN_RESOLVE_CONTAINER_ID": str(stub_bin / "resolve-container-id"),
    }
    (workdir / "extra.json").write_text(
        json.dumps(
            {
                "MASK_CREDENTIALS_IN_LOGS": False,
                "APPLICATIONS_WHITELIST": whitelist or [],
                "handoff_data": DATA,
                "openbao_kv_login": {"role_id": "role", "secret_id": "secret"},
                **mode,
                **(extra or {}),
            }
        ),
        encoding="utf-8",
    )
    dump_yaml(
        workdir / "play.yml",
        [{"hosts": "all", "gather_facts": False, "tasks": tasks}],
    )
    env = {
        **os.environ,
        "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
        "ANSIBLE_LOCAL_TEMP": str(workdir / "ansible-local"),
        "ANSIBLE_REMOTE_TEMP": str(workdir / "ansible-remote"),
        "ANSIBLE_NOCOLOR": "1",
        "PYTHONPATH": str(PROJECT_ROOT),
        "PATH": f"{stub_bin}{os.pathsep}{os.environ['PATH']}",
        "STUB_DIR": str(workdir),
        "STUB_TARGET": SWARM_TASK if swarm else "openbao",
        "STUB_SWARM_TASK": SWARM_TASK,
    }
    argv = [
        _playbook(),
        "-i",
        str(workdir / "inventory.yml"),
        "-e",
        f"@{workdir / 'extra.json'}",
        str(workdir / "play.yml"),
    ]
    if limit:
        argv[1:1] = ["--limit", limit]
    return subprocess.run(
        argv,
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def _calls(workdir: Path) -> list[str]:
    log = workdir / "calls"
    return read_text(str(log)).splitlines() if log.exists() else []


def _queue(workdir: Path, name: str) -> object:
    return json.loads(read_text(str(workdir / f"{name}.json")))


@unittest.skipUnless(_playbook(), "ansible-playbook is required")
class TestKvHandoff(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.workdir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def assert_ran(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_no_data(result)

    def assert_no_data(self, result: subprocess.CompletedProcess[str]) -> None:
        for value in DATA.values():
            self.assertNotIn(value, result.stdout + result.stderr)

    def _vvv_write(self, *, masked: bool) -> subprocess.CompletedProcess[str]:
        with unittest.mock.patch.dict(os.environ, VVV_WITH_MODULE_ARGS):
            return _run(
                self.workdir,
                [_openbao_up(self.workdir), _include_by_path()],
                extra={"MASK_CREDENTIALS_IN_LOGS": masked},
            )

    def test_a_role_including_kv_yml_by_path_writes_without_openbao_vars(
        self,
    ) -> None:
        result = _run(
            self.workdir,
            [_openbao_up(self.workdir), _include_by_path()],
            swarm=True,
        )
        self.assert_ran(result)
        self.assertEqual(_calls(self.workdir), CALLS)

    def test_masked_credentials_keep_the_data_out_of_a_vvv_log(self) -> None:
        result = self._vvv_write(masked=True)
        self.assert_ran(result)
        self.assertEqual(_calls(self.workdir), CALLS)

    def test_negative_control_an_unmasked_vvv_log_shows_the_data(self) -> None:
        result = self._vvv_write(masked=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for value in DATA.values():
            self.assertIn(value, result.stdout + result.stderr)

    def test_negative_control_the_direct_write_fails_before_openbao_runs(self) -> None:
        result = _run(self.workdir, [_include("utils/kv.yml")])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No such container: openbao", result.stdout + result.stderr)

    def test_a_write_before_openbao_is_queued_and_written_once_openbao_runs(
        self,
    ) -> None:
        result = _run(
            self.workdir,
            [
                _include("utils/kv_handoff.yml"),
                _report(self.workdir, "queued"),
                _openbao_up(self.workdir),
                _flush(),
                _report(self.workdir, "flushed"),
                *_guard(),
            ],
            whitelist=["web-app-semaphore", "web-app-openbao"],
        )
        self.assert_ran(result)
        self.assertEqual(
            _queue(self.workdir, "queued"),
            [{"state": "present", "mount": MOUNT, "path": PATH, "data": DATA}],
        )
        self.assertEqual(_calls(self.workdir), CALLS)
        self.assertEqual(_queue(self.workdir, "flushed"), [])

    def test_a_write_after_the_flush_goes_straight_to_openbao(self) -> None:
        result = _run(
            self.workdir,
            [
                _openbao_up(self.workdir),
                _flush(),
                _include("utils/kv_handoff.yml"),
                _report(self.workdir, "after"),
                *_guard(),
            ],
        )
        self.assert_ran(result)
        self.assertEqual(_calls(self.workdir), CALLS)
        self.assertEqual(_queue(self.workdir, "after"), [])

    def test_openbao_the_loader_preloads_for_a_whitelisted_semaphore_gets_the_queue(
        self,
    ) -> None:
        result = _run(
            self.workdir,
            [
                _preload(["web-app-openbao", "web-app-semaphore"]),
                _include("utils/kv_handoff.yml"),
                _report(self.workdir, "queued"),
                _openbao_up(self.workdir),
                _flush(),
                *_guard(),
            ],
            whitelist=["web-app-semaphore"],
        )
        self.assert_ran(result)
        self.assertEqual(len(_queue(self.workdir, "queued")), 1)
        self.assertEqual(_calls(self.workdir), CALLS)

    def test_a_running_openbao_outside_the_preload_closure_is_written_directly(
        self,
    ) -> None:
        result = _run(
            self.workdir,
            [
                _preload(["web-app-semaphore"]),
                _openbao_up(self.workdir),
                _include("utils/kv_handoff.yml"),
                _report(self.workdir, "update"),
                *_guard(),
            ],
            whitelist=["web-app-semaphore"],
        )
        self.assert_ran(result)
        self.assertEqual(_calls(self.workdir), CALLS)
        self.assertIsNone(_queue(self.workdir, "update"))

    def test_swarm_writes_reach_the_task_container_of_the_openbao_service(
        self,
    ) -> None:
        result = _run(
            self.workdir,
            [
                _include("utils/kv_handoff.yml"),
                _openbao_up(self.workdir),
                _flush(),
                *_guard(),
            ],
            swarm=True,
        )
        self.assert_ran(result)
        self.assertEqual(_calls(self.workdir), CALLS)

    def test_negative_control_the_bare_service_name_misses_on_swarm(self) -> None:
        result = _run(
            self.workdir,
            [_openbao_up(self.workdir), _include("utils/kv.yml")],
            swarm=True,
            extra={"DEPLOYMENT_MODE": "compose"},
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No such container: openbao", result.stdout + result.stderr)
        self.assertEqual(_calls(self.workdir), [])

    def test_a_running_openbao_outside_the_limit_is_written_directly(self) -> None:
        result = _run(
            self.workdir,
            [
                _openbao_up(self.workdir),
                _include("utils/kv_handoff.yml"),
                _report(self.workdir, "limited"),
                *_guard(),
            ],
            groups=TWO_HOSTS,
            limit="app",
        )
        self.assert_ran(result)
        self.assertEqual(_calls(self.workdir), CALLS)
        self.assertIsNone(_queue(self.workdir, "limited"))

    def _queue_on_two_hosts(self, app_data: dict) -> subprocess.CompletedProcess[str]:
        return _run(
            self.workdir,
            [_include_per_host(), _openbao_up(self.workdir), _flush_on_openbao()],
            groups=TWO_HOSTS,
            extra={"handoff_by_host": {"bao": DATA, "app": app_data}},
        )

    def test_two_hosts_queuing_one_key_alike_write_it_once(self) -> None:
        result = self._queue_on_two_hosts(DATA)
        self.assert_ran(result)
        self.assertEqual(_calls(self.workdir), CALLS)

    def test_two_hosts_queuing_one_key_apart_fail_the_flush_before_any_write(
        self,
    ) -> None:
        other = {**DATA, "cloudflare_zones_token": "zone-token-other-77d0"}
        result = self._queue_on_two_hosts(other)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"{MOUNT}/{PATH}", result.stdout)
        self.assertEqual(_calls(self.workdir), [])
        self.assert_no_data(result)
        self.assertNotIn(other["cloudflare_zones_token"], result.stdout + result.stderr)

    def test_a_queue_no_openbao_run_wrote_fails_the_destructor(self) -> None:
        result = _run(self.workdir, [_include("utils/kv_handoff.yml"), *_guard()])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"{MOUNT}/{PATH}", result.stdout)
        self.assertIn("never came", result.stdout)
        self.assertEqual(_calls(self.workdir), [])
        self.assert_no_data(result)


if __name__ == "__main__":
    unittest.main()
