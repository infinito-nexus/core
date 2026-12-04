from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

SCAN = "scan.test.service"
PLAIN = "plain.test.service"
NEXT_STEP = "next step"
AWAITED = "awaited"
UNLOCKED = "unlocked"
SCAN_RUN_SECONDS = 3
SETTLE_SECONDS = 20
SINGLE = ("node",)
REFUSING = "node-a"
STARTED = "node-b"

FAKE_SYSTEMCTL = """#!/bin/sh
log="$FAKE_SYSTEMCTL_LOG"
state="$FAKE_SYSTEMCTL_STATE/${FAKE_HOST:-node}"
mkdir -p "$state"
[ "$1" = "--no-pager" ] && shift
command="$1"
eval "unit=\\${$#}"
unit=$(printf '%s' "$unit" | tr -d "'")
tag="$unit${FAKE_HOST:+@$FAKE_HOST}"
case "$command" in
show)
  load=loaded
  active=inactive
  result=success
  [ -f "$state/$unit.load" ] && load=$(cat "$state/$unit.load")
  [ -f "$state/$unit.active" ] && active=$(cat "$state/$unit.active")
  [ -f "$state/$unit.result" ] && result=$(cat "$state/$unit.result")
  printf 'Id=%s\\nNames=%s\\nLoadState=%s\\nActiveState=%s\\n' "$unit" "$unit" "$load" "$active"
  printf 'Result=%s\\nSubState=dead\\nUnitFileState=static\\n' "$result"
  ;;
start|restart)
  printf 'start %s\\n' "$tag" >> "$log"
  if [ -n "$FAKE_HOST" ] && [ "$FAKE_HOST" = "$FAKE_SYSTEMCTL_REFUSE_HOST" ]; then
    printf 'refused %s\\n' "$tag" >> "$log"
    echo failed > "$state/$unit.active"
    echo exit-code > "$state/$unit.result"
    exit 1
  fi
  if [ "$unit" = "$FAKE_SYSTEMCTL_EXEC" ]; then
    printf 'probe %s\\n' "$tag" >> "$log"
    echo active > "$state/$unit.active"
    [ -n "$FAKE_SYSTEMCTL_GONE" ] && echo not-found > "$state/$unit.load"
    (
      waited=0
      while [ "$waited" -lt 50 ] && ! grep -qx "$FAKE_SYSTEMCTL_RELEASE" "$log"; do
        sleep 0.2
        waited=$((waited + 1))
      done
      sleep "$FAKE_SYSTEMCTL_RUN_SECONDS"
      printf 'done %s\\n' "$tag" >> "$log"
      if [ "$unit" = "$FAKE_SYSTEMCTL_FAIL" ]; then
        echo exit-code > "$state/$unit.result"
        echo failed > "$state/$unit.active"
      else
        echo inactive > "$state/$unit.active"
      fi
    ) </dev/null >/dev/null 2>&1 &
    exit 0
  fi
  printf 'done %s\\n' "$tag" >> "$log"
  [ "$unit" != "$FAKE_SYSTEMCTL_FAIL" ]
  ;;
esac
"""


class _Sandbox:
    """
    Args:
        work: the empty directory everything lives in.
    """

    def __init__(self, work: Path) -> None:
        self.work = work
        self.log = work / "units.log"
        self.log.write_text("")
        self.state = work / "units"
        self.state.mkdir()
        bin_dir = work / "bin"
        bin_dir.mkdir()
        systemctl = bin_dir / "systemctl"
        systemctl.write_text(FAKE_SYSTEMCTL)
        systemctl.chmod(systemctl.stat().st_mode | stat.S_IXUSR)
        self.bin = bin_dir
        (work / "tasks").symlink_to(PROJECT_ROOT / "tasks")
        self.playbook = work / "playbook.yml"
        dump_yaml(
            self.playbook,
            [
                {
                    "hosts": "all",
                    "gather_facts": False,
                    "tasks": [
                        {"include_role": {"name": "sys-service-terminator"}},
                        self._marker(NEXT_STEP),
                        self._await(),
                        self._marker(AWAITED),
                    ],
                }
            ],
        )
        self.fatal_playbook = work / "fatal.yml"
        dump_yaml(
            self.fatal_playbook,
            [
                {
                    "hosts": "all",
                    "gather_facts": False,
                    "any_errors_fatal": True,
                    "environment": {"FAKE_HOST": "{{ inventory_hostname }}"},
                    "tasks": [
                        {
                            "block": [
                                {"include_role": {"name": "sys-service-terminator"}},
                                self._marker(NEXT_STEP),
                            ],
                            "always": [
                                {
                                    "block": [self._await()],
                                    "always": [
                                        self._marker(
                                            f"{UNLOCKED} {{{{ inventory_hostname }}}}"
                                        )
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ],
        )

    def _marker(self, line: str) -> dict:
        return {"ansible.builtin.lineinfile": {"path": str(self.log), "line": line}}

    def _await(self) -> dict:
        return {
            "include_role": {
                "name": "sys-service-terminator",
                "tasks_from": "03_await.yml",
            }
        }

    def markers(self) -> list[str]:
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir log

    def settle(self, done: str) -> None:
        deadline = time.monotonic() + SETTLE_SECONDS
        while done not in self.markers() and time.monotonic() < deadline:
            time.sleep(0.2)

    def play(
        self,
        detached: list[str],
        fail: str,
        hosts: tuple[str, ...],
        host_vars: dict,
        env: dict,
    ) -> tuple[list[str], subprocess.CompletedProcess]:
        """
        Args:
            detached: the units sys-service queued to await after the next step.
            fail: the unit whose run exits non-zero, or ``""``.
            hosts: the inventory hosts; more than one plays the fatal playbook,
                its await in the ``always`` section as the destructor has it.
            host_vars: extra variables of every host.
            env: extra environment of the fake systemctl.

        Returns:
            The unit and step markers in the order they were written, once the
            scan ended, and the run.
        """
        inventory = self.work / "inventory.yml"
        dump_yaml(
            inventory,
            {
                "all": {
                    "hosts": {
                        host: {
                            "ansible_connection": "local",
                            "ansible_python_interpreter": sys.executable,
                            "ansible_become": False,
                            "DEBUG": True,
                            "IS_COMPOSE_MODE": True,
                            "IS_SWARM_MODE": False,
                            "system_service_run_list": [SCAN, PLAIN],
                            "system_service_run_once_list": [SCAN],
                            "system_service_run_detached_list": detached,
                            **host_vars,
                        }
                        for host in hosts
                    }
                }
            },
        )
        run_env = dict(os.environ)
        run_env.update(
            {
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(self.work / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(self.work / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
                "ANSIBLE_FORKS": "1",
                "PATH": f"{self.bin}{os.pathsep}{run_env['PATH']}",
                "PYTHONPATH": str(PROJECT_ROOT),
                "FAKE_SYSTEMCTL_LOG": str(self.log),
                "FAKE_SYSTEMCTL_STATE": str(self.state),
                "FAKE_SYSTEMCTL_EXEC": SCAN,
                "FAKE_SYSTEMCTL_RELEASE": NEXT_STEP,
                "FAKE_SYSTEMCTL_RUN_SECONDS": str(SCAN_RUN_SECONDS),
                "FAKE_SYSTEMCTL_FAIL": fail,
                **env,
            }
        )
        fatal = len(hosts) > 1
        result = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                str(inventory),
                str(self.fatal_playbook if fatal else self.playbook),
            ],
            cwd=str(PROJECT_ROOT),
            env=run_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.settle(f"done {SCAN}@{STARTED}" if fatal else f"done {SCAN}")
        return self.markers(), result


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestADetachedUnit(unittest.TestCase):
    def setUp(self) -> None:
        work = Path(tempfile.mkdtemp(prefix="terminator-detached-"))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        self.box = _Sandbox(work)

    def test_the_probe_ends_before_the_next_step_and_the_play_awaits_the_scan(self):
        markers, result = self.box.play([SCAN], "", SINGLE, {}, {})

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(markers.index(f"probe {SCAN}"), markers.index(NEXT_STEP))
        self.assertLess(markers.index(f"done {PLAIN}"), markers.index(NEXT_STEP))
        self.assertLess(markers.index(NEXT_STEP), markers.index(f"done {SCAN}"))
        self.assertLess(markers.index(f"done {SCAN}"), markers.index(AWAITED))
        self.assertEqual(markers.count(f"start {SCAN}"), 1)

    def test_a_failing_scan_fails_the_play_at_the_await(self):
        markers, result = self.box.play([SCAN], SCAN, SINGLE, {}, {})

        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(NEXT_STEP, markers)
        self.assertNotIn(AWAITED, markers)
        self.assertIn(f"{SCAN} did not end with Result=success", result.stdout)
        self.assertEqual(markers.count(f"start {SCAN}"), 1)

    def test_a_scan_outlasting_the_await_fails_it_by_name(self):
        markers, result = self.box.play(
            [SCAN],
            "",
            SINGLE,
            {"SYS_SERVICE_RUNNER_DETACHED_TIME": 5},
            {"FAKE_SYSTEMCTL_RUN_SECONDS": "15"},
        )

        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn(AWAITED, markers)
        self.assertIn(f"{SCAN} did not end with Result=success", result.stdout)

    def test_a_unit_systemd_no_longer_knows_fails_the_await(self):
        markers, result = self.box.play(
            [SCAN], "", SINGLE, {}, {"FAKE_SYSTEMCTL_GONE": "1"}
        )

        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn(AWAITED, markers)
        self.assertIn(f"{SCAN} did not end with Result=success", result.stdout)

    def test_a_start_refused_on_one_host_still_awaits_the_scan_of_another(self):
        markers, result = self.box.play(
            [SCAN],
            "",
            (REFUSING, STARTED),
            {},
            {"FAKE_SYSTEMCTL_REFUSE_HOST": REFUSING},
        )

        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"refused {SCAN}@{REFUSING}", markers)
        self.assertIn(f"probe {SCAN}@{STARTED}", markers)
        self.assertIn(f"{UNLOCKED} {STARTED}", markers, markers)
        self.assertIn(f"done {SCAN}@{STARTED}", markers, markers)
        self.assertLess(
            markers.index(f"done {SCAN}@{STARTED}"),
            markers.index(f"{UNLOCKED} {STARTED}"),
            markers,
        )

    def test_negative_control_a_unit_not_awaited_fails_unnoticed(self):
        markers, result = self.box.play([], SCAN, SINGLE, {}, {})

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"done {SCAN}", markers)


if __name__ == "__main__":
    unittest.main()
