import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/sys-svc-container/files/shell/reconcile_runtime.sh"

SYSTEMCTL_STUB = """#!/bin/sh
echo "systemctl $*" >>"$STUB_LOG"
listed() { printf '%s\\n' "$2" | grep -qxF "$1"; }
case "$1" in
show)
\tvalue="$(grep -E "^$4 " "$STUB_TIMES" | awk '{print $2}')"
\techo "${value:-0}"
\t;;
list-units)
\tshift
\tpattern=""
\twant_active=0
\tfor arg in "$@"; do
\t\tcase "$arg" in
\t\t--state=active) want_active=1 ;;
\t\t--*) ;;
\t\t*) pattern="$arg" ;;
\t\tesac
\tdone
\tfor unit in $STUB_SCOPES; do
\t\tcase "$unit" in
\t\t$pattern) ;;
\t\t*) continue ;;
\t\tesac
\t\tif [ "$want_active" -eq 1 ] && listed "$unit" "$STUB_INACTIVE"; then
\t\t\tcontinue
\t\tfi
\t\techo "$unit"
\tdone
\t;;
stop)
\tshift
\tfor unit in "$@"; do
\t\tlisted "$unit" "$STUB_STOP_RC5" && exit 5
\t\tlisted "$unit" "$STUB_STOP_FAIL" && exit 1
\t\tlisted "$unit" "$STUB_STOP_TIMEOUT" && exit 124
\t\techo "$unit" >>"$STUB_STOPPED"
\tdone
\t;;
start)
\tlisted "$2" "$STUB_START_FAIL" && exit 1
\t;;
restart)
\tlisted "$2" "$STUB_RESTART_FAIL" && exit 1
\t;;
is-active)
\tif [ "$2" = docker.service ]; then
\t\techo "$STUB_DOCKER_STATE"
\t\texit 0
\tfi
\tlisted "$2" "$STUB_STICKY" && { echo active; exit 0; }
\tif grep -qxF "$2" "$STUB_STOPPED" 2>/dev/null; then
\t\techo inactive
\t\texit 3
\tfi
\techo active
\t;;
esac
exit 0
"""

PACKAGE_MANAGER_STUB = """#!/bin/sh
tool="$(basename "$0")"
echo "$tool $*" >>"$STUB_LOG"
case "$tool $*" in
"apt-get "*" install "*)
\tcase "$*" in
\t*--allow-change-held-packages*) ;;
\t*)
\t\techo "E: Held packages were changed and -y was used without --allow-change-held-packages." >&2
\t\texit 100
\t\t;;
\tesac
\t;;
esac
if [ "$tool" = dnf5 ]; then
\tfor arg in "$@"; do
\t\tcase "$arg" in
\t\t--quiet | --assumeyes | --cacheonly) ;;
\t\tcheck-upgrade | upgrade | clean) break ;;
\t\t*)
\t\t\techo "Unknown argument \\"$arg\\" for command \\"dnf5\\"." >&2
\t\t\texit 2
\t\t\t;;
\t\tesac
\tdone
fi
case "$tool $*" in
"dnf --quiet check-update"* | "dnf5 --quiet check-upgrade"*)
\t[ "$STUB_PROBE_FAIL" = 1 ] && exit 1
\t[ "$STUB_UPGRADABLE" = 1 ] && exit 100
\texit 0
\t;;
"apt-get --simulate"*)
\t[ "$STUB_PROBE_FAIL" = 1 ] && exit 100
\t[ "$STUB_UPGRADABLE" = 1 ] && echo "Inst docker-ce [1] (2 stable [amd64])"
\texit 0
\t;;
"pacman --query"*)
\t[ "$STUB_UPGRADABLE" = 1 ] && exit 0
\texit 1
\t;;
*--downloadonly* | *--download-only*)
\techo x >>"$STUB_DOWNLOADS"
\t[ "$(wc -l <"$STUB_DOWNLOADS")" -le "$STUB_DOWNLOAD_FAILS" ] && exit 1
\texit 0
\t;;
"dnf clean metadata" | "dnf5 clean metadata" | "apt-get update")
\texit 0
\t;;
esac
if [ "$STUB_INSTALL_SIGNAL" = 1 ]; then
\tscript="$PPID"
\t[ "$(cat "/proc/$script/comm")" = timeout ] && script="$(awk '{print $4}' "/proc/$script/stat")"
\tkill -TERM "$script"
\texit 0
fi
[ "$STUB_INSTALL_HANG" = 1 ] && exec /bin/sleep 30
[ "$STUB_UPGRADE_FAIL" = 1 ] && exit 1
exit 0
"""

RUNTIME = ("containerd.io", "docker-ce")
DNF_INSTALL = "dnf --assumeyes --cacheonly upgrade containerd.io docker-ce"
DNF_MANAGERS = ("dnf", "dnf5")


def dnf_install(manager):
    return f"{manager} --assumeyes --cacheonly upgrade containerd.io docker-ce"


def dnf_download(manager):
    return f"{manager} --assumeyes upgrade --downloadonly containerd.io docker-ce"


APT_DOWNLOAD = (
    "apt-get --assume-yes --download-only --only-upgrade "
    "--allow-change-held-packages install containerd.io docker-ce"
)


class TestReconcileRuntime(unittest.TestCase):
    def run_script(
        self,
        *,
        times,
        scopes,
        manager="dnf",
        packages=RUNTIME,
        package_timeout=60,
        upgradable=False,
        probe_fail=False,
        download_fails=0,
        install_signal=False,
        install_hang=False,
        upgrade_fail=False,
        inactive=(),
        stop_rc5=(),
        stop_fail=(),
        stop_timeout=(),
        sticky=(),
        start_fail=(),
        restart_fail=(),
        docker_state="active",
    ):
        """Args:
            manager: the package manager the script is called with.
            packages: the runtime packages the script is called with.
            package_timeout: seconds each package manager call may take.
            upgradable: whether the package manager offers a runtime upgrade.
            probe_fail: whether the package manager's upgrade probe errors.
            download_fails: how many download attempts fail before one works.
            install_signal: whether the install sends SIGTERM to the script.
            install_hang: whether the install outlasts package_timeout.
            upgrade_fail: whether the runtime install exits 1.
            times: unit name -> ActiveEnterTimestampMonotonic. Units left out
                answer 0, which is what systemd reports for a unit it no
                longer knows.
            scopes: unit names systemd knows, filtered by the glob and the
                state selector the script passes to `list-units`.
            inactive: the subset of scopes that are not active.
            stop_rc5: units whose stop exits 5, systemd's "no such unit".
            stop_fail: units whose stop exits 1.
            stop_timeout: units whose stop exits 124, what timeout(1) returns
                when it kills the call.
            sticky: units that keep reporting active after being stopped.
            start_fail: units whose start exits 1.
            restart_fail: units whose restart exits 1.
            docker_state: what `systemctl is-active docker.service` answers.

        Returns:
            Tuple of exit code, combined output and the recorded invocations.
        """
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp)
            log = bin_dir / "calls.log"
            times_file = bin_dir / "times"
            times_file.write_text(
                "".join(f"{unit} {value}\n" for unit, value in times.items())
            )
            stub = bin_dir / "systemctl"
            stub.write_text(SYSTEMCTL_STUB)
            stub.chmod(0o755)
            for tool in ("dnf", "dnf5", "apt-get", "pacman"):
                package_manager = bin_dir / tool
                package_manager.write_text(PACKAGE_MANAGER_STUB)
                package_manager.chmod(0o755)
            no_sleep = bin_dir / "sleep"
            no_sleep.write_text("#!/bin/sh\nexit 0\n")
            no_sleep.chmod(0o755)
            env = dict(os.environ)
            env.update(
                PATH=f"{bin_dir}{os.pathsep}{env['PATH']}",
                STUB_LOG=str(log),
                STUB_TIMES=str(times_file),
                STUB_STOPPED=str(bin_dir / "stopped"),
                STUB_SCOPES=" ".join(scopes),
                STUB_INACTIVE="\n".join(inactive),
                STUB_STOP_RC5="\n".join(stop_rc5),
                STUB_STOP_FAIL="\n".join(stop_fail),
                STUB_STOP_TIMEOUT="\n".join(stop_timeout),
                STUB_STICKY="\n".join(sticky),
                STUB_START_FAIL="\n".join(start_fail),
                STUB_RESTART_FAIL="\n".join(restart_fail),
                STUB_DOCKER_STATE=docker_state,
                STUB_UPGRADABLE=str(int(upgradable)),
                STUB_PROBE_FAIL=str(int(probe_fail)),
                STUB_UPGRADE_FAIL=str(int(upgrade_fail)),
                STUB_DOWNLOADS=str(bin_dir / "downloads"),
                STUB_DOWNLOAD_FAILS=str(download_fails),
                STUB_INSTALL_SIGNAL=str(int(install_signal)),
                STUB_INSTALL_HANG=str(int(install_hang)),
            )
            done = subprocess.run(
                ["bash", str(SCRIPT), str(package_timeout), manager, *packages],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            calls = read_text(str(log)) if log.exists() else ""
            return done.returncode, done.stdout + done.stderr, calls

    def test_healthy_node_changes_nothing(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100, "docker-any.scope": 300},
            scopes=["docker-any.scope"],
        )
        self.assertEqual(code, 0)
        self.assertIn("UNCHANGED", out)
        self.assertNotIn("systemctl stop", calls)
        self.assertNotIn("systemctl start", calls)
        self.assertNotIn("systemctl restart", calls)
        self.assertNotIn("dnf --assumeyes", calls)

    def test_without_a_running_containerd_it_does_nothing(self):
        code, out, calls = self.run_script(times={}, scopes=["docker-any.scope"])
        self.assertEqual(code, 0)
        self.assertIn("no running containerd", out)
        self.assertNotIn("systemctl stop", calls)

    def test_scope_older_than_the_restarted_containerd_is_reaped(self):
        code, out, calls = self.run_script(
            times={
                "containerd.service": 300,
                "docker-orphan.scope": 150,
                "docker-fresh.scope": 400,
            },
            scopes=["docker-orphan.scope", "docker-fresh.scope"],
        )
        self.assertEqual(code, 0)
        self.assertIn("RECONCILED: 1 orphaned container scope(s)", out)
        self.assertIn("systemctl stop docker-orphan.scope", calls)
        self.assertNotIn("stop docker-fresh.scope", calls)
        self.assertIn("systemctl start docker.service", calls)
        self.assertNotIn("--no-block", calls)

    def test_dockerd_is_down_for_the_whole_reap(self):
        code, out, calls = self.run_script(
            times={
                "containerd.service": 300,
                "docker-first.scope": 150,
                "docker-last.scope": 160,
            },
            scopes=["docker-first.scope", "docker-last.scope"],
        )
        self.assertEqual(code, 0)
        self.assertIn("RECONCILED: 2 orphaned container scope(s)", out)
        lines = calls.splitlines()
        docker_stop = lines.index("systemctl stop docker.service")
        last_reap = lines.index("systemctl stop docker-last.scope")
        containerd_restart = lines.index("systemctl restart containerd.service")
        docker_start = lines.index("systemctl start docker.service")
        self.assertLess(docker_stop, lines.index("systemctl stop docker-first.scope"))
        self.assertLess(last_reap, containerd_restart)
        self.assertLess(containerd_restart, docker_start)
        self.assertNotIn("systemctl restart docker.service", calls)

    def test_an_available_upgrade_runs_while_dockerd_is_down(self):
        for manager in DNF_MANAGERS:
            with self.subTest(manager=manager):
                code, out, calls = self.run_script(
                    times={"containerd.service": 100, "docker-live.scope": 300},
                    scopes=["docker-live.scope"],
                    manager=manager,
                    upgradable=True,
                )
                self.assertEqual(code, 0, out)
                self.assertIn("RECONCILED: containerd.io docker-ce upgraded", out)
                lines = calls.splitlines()
                download = lines.index(dnf_download(manager))
                upgrade = lines.index(dnf_install(manager))
                stops = [
                    index
                    for index, line in enumerate(lines)
                    if line == "systemctl stop docker.service"
                ]
                containerd_restart = lines.index("systemctl restart containerd.service")
                self.assertLess(download, stops[0])
                self.assertLess(stops[0], upgrade)
                self.assertTrue(upgrade < stops[1] < containerd_restart)
                self.assertLess(
                    containerd_restart, lines.index("systemctl start docker.service")
                )
                self.assertNotIn("stop docker-live.scope", calls)

    def test_a_current_runtime_is_left_alone(self):
        for manager in DNF_MANAGERS:
            with self.subTest(manager=manager):
                code, out, calls = self.run_script(
                    times={"containerd.service": 100}, scopes=[], manager=manager
                )
                self.assertEqual(code, 0, out)
                self.assertIn("UNCHANGED", out)
                self.assertNotIn("systemctl stop", calls)

    def test_a_download_failing_twice_leaves_dockerd_untouched(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100},
            scopes=[],
            upgradable=True,
            download_fails=2,
        )
        self.assertEqual(code, 1)
        self.assertIn("could not download containerd.io docker-ce", out)
        self.assertNotIn("systemctl stop", calls)
        self.assertNotIn("systemctl start", calls)
        self.assertNotIn(DNF_INSTALL, calls)

    def test_a_failed_download_is_retried_after_a_metadata_refresh(self):
        for manager, refresh_call, download_call in (
            ("dnf", "dnf clean metadata", dnf_download("dnf")),
            ("dnf5", "dnf5 clean metadata", dnf_download("dnf5")),
            ("apt", "apt-get update", APT_DOWNLOAD),
        ):
            with self.subTest(manager=manager):
                code, out, calls = self.run_script(
                    times={"containerd.service": 100},
                    scopes=[],
                    manager=manager,
                    upgradable=True,
                    download_fails=1,
                )
                self.assertEqual(code, 0, out)
                lines = calls.splitlines()
                refresh = lines.index(refresh_call)
                downloads = [
                    index for index, line in enumerate(lines) if line == download_call
                ]
                self.assertEqual(len(downloads), 2)
                self.assertTrue(downloads[0] < refresh < downloads[1])
                self.assertLess(
                    downloads[1], lines.index("systemctl stop docker.service")
                )

    def test_a_failed_pacman_download_leaves_dockerd_untouched_without_a_resync(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100},
            scopes=[],
            manager="pacman",
            packages=("docker",),
            upgradable=True,
            download_fails=1,
        )
        self.assertEqual(code, 1)
        self.assertIn("could not download docker", out)
        pacman_calls = [
            line for line in calls.splitlines() if line.startswith("pacman")
        ]
        self.assertEqual(
            pacman_calls,
            [
                "pacman --query --upgrades --quiet docker",
                "pacman --sync --downloadonly --noconfirm docker",
            ],
        )
        self.assertNotIn("systemctl stop", calls)
        self.assertNotIn("systemctl start", calls)

    def test_a_signal_in_the_stopped_window_brings_dockerd_back(self):
        code, _, calls = self.run_script(
            times={"containerd.service": 100},
            scopes=[],
            upgradable=True,
            install_signal=True,
        )
        self.assertNotEqual(code, 0)
        lines = calls.splitlines()
        self.assertLess(
            lines.index(DNF_INSTALL), lines.index("systemctl start docker.service")
        )
        self.assertNotIn("systemctl restart containerd.service", calls)

    def test_an_install_outlasting_its_timeout_brings_dockerd_back(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100},
            scopes=[],
            upgradable=True,
            install_hang=True,
            package_timeout=1,
        )
        self.assertEqual(code, 1)
        self.assertIn("rc 124", out)
        lines = calls.splitlines()
        self.assertLess(
            lines.index(DNF_INSTALL), lines.index("systemctl start docker.service")
        )

    def test_apt_upgrades_the_held_runtime(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100},
            scopes=[],
            manager="apt",
            upgradable=True,
        )
        self.assertEqual(code, 0, out)
        self.assertIn("upgraded", out)
        self.assertIn("--download-only", calls)
        self.assertIn("--no-download", calls)

    def test_apt_without_an_upgrade_changes_nothing(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100}, scopes=[], manager="apt"
        )
        self.assertEqual(code, 0, out)
        self.assertIn("UNCHANGED", out)
        self.assertNotIn("systemctl stop", calls)

    def test_pacman_upgrades_the_runtime_it_offers(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100},
            scopes=[],
            manager="pacman",
            packages=("docker",),
            upgradable=True,
        )
        self.assertEqual(code, 0, out)
        self.assertIn("pacman --sync --downloadonly --noconfirm docker", calls)
        self.assertIn("pacman --sync --noconfirm docker", calls)

    def test_a_failing_probe_aborts_before_dockerd_stops(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100}, scopes=[], probe_fail=True
        )
        self.assertEqual(code, 1)
        self.assertIn("check-update failed", out)
        self.assertNotIn("systemctl stop", calls)

    def test_an_unknown_package_manager_aborts_before_dockerd_stops(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100}, scopes=[], manager="zypper"
        )
        self.assertEqual(code, 1)
        self.assertIn("no runtime upgrade for package manager zypper", out)
        self.assertNotIn("systemctl stop", calls)

    def test_a_failing_upgrade_brings_dockerd_back(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 100},
            scopes=[],
            upgradable=True,
            upgrade_fail=True,
        )
        self.assertEqual(code, 1)
        self.assertIn("could not upgrade containerd.io docker-ce", out)
        self.assertIn("systemctl start docker.service", calls)

    def test_a_containerd_that_will_not_restart_aborts_and_brings_dockerd_back(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 300, "docker-orphan.scope": 150},
            scopes=["docker-orphan.scope"],
            restart_fail=["containerd.service"],
        )
        self.assertEqual(code, 1)
        self.assertIn("could not restart containerd.service", out)
        self.assertIn("systemctl start docker.service", calls)

    def test_a_dockerd_that_will_not_stop_aborts_before_reaping(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 300, "docker-orphan.scope": 150},
            scopes=["docker-orphan.scope"],
            stop_fail=["docker.service"],
        )
        self.assertEqual(code, 1)
        self.assertIn("could not stop docker.service", out)
        self.assertNotIn("stop docker-orphan.scope", calls)
        self.assertIn("systemctl start docker.service", calls)

    def test_an_inactive_scope_is_left_alone(self):
        code, out, calls = self.run_script(
            times={
                "containerd.service": 300,
                "docker-dead.scope": 150,
                "docker-orphan.scope": 150,
            },
            scopes=["docker-dead.scope", "docker-orphan.scope"],
            inactive=["docker-dead.scope"],
        )
        self.assertEqual(code, 0)
        self.assertIn("RECONCILED: 1 orphaned container scope(s)", out)
        self.assertNotIn("stop docker-dead.scope", calls)

    def test_units_outside_the_docker_scope_namespace_are_left_alone(self):
        code, out, calls = self.run_script(
            times={
                "containerd.service": 300,
                "sshd.service": 150,
                "docker-orphan.scope": 150,
            },
            scopes=["sshd.service", "docker-orphan.scope"],
        )
        self.assertEqual(code, 0)
        self.assertIn("RECONCILED: 1 orphaned container scope(s)", out)
        self.assertNotIn("stop sshd.service", calls)

    def test_a_vanished_unit_is_not_mistaken_for_an_orphan(self):
        """systemd answers 0 for a unit it no longer knows, and 0 would sort
        before every real timestamp."""
        code, out, calls = self.run_script(
            times={"containerd.service": 300},
            scopes=["docker-gone.scope"],
        )
        self.assertEqual(code, 0)
        self.assertIn("UNCHANGED", out)
        self.assertNotIn("systemctl stop", calls)

    def test_a_scope_that_stops_itself_mid_run_is_tolerated(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 300, "docker-racing.scope": 150},
            scopes=["docker-racing.scope"],
            stop_rc5=["docker-racing.scope"],
        )
        self.assertEqual(code, 0)
        self.assertIn("already gone away", out)
        self.assertIn("systemctl start docker.service", calls)

    def test_a_failing_stop_aborts_and_brings_dockerd_back(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 300, "docker-stuck.scope": 150},
            scopes=["docker-stuck.scope"],
            stop_fail=["docker-stuck.scope"],
        )
        self.assertEqual(code, 1)
        self.assertIn("could not stop docker-stuck.scope", out)
        self.assertIn("systemctl start docker.service", calls)

    def test_a_stop_that_outlasts_the_timeout_aborts(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 300, "docker-wedged.scope": 150},
            scopes=["docker-wedged.scope"],
            stop_timeout=["docker-wedged.scope"],
        )
        self.assertEqual(code, 1)
        self.assertIn("rc 124", out)
        self.assertIn("systemctl start docker.service", calls)

    def test_a_scope_surviving_its_stop_aborts(self):
        code, out, calls = self.run_script(
            times={"containerd.service": 300, "docker-undead.scope": 150},
            scopes=["docker-undead.scope"],
            sticky=["docker-undead.scope"],
        )
        self.assertEqual(code, 1)
        self.assertIn("still active after being stopped", out)
        self.assertIn("systemctl start docker.service", calls)

    def test_a_dockerd_that_does_not_come_back_aborts(self):
        code, out, _ = self.run_script(
            times={"containerd.service": 300, "docker-orphan.scope": 150},
            scopes=["docker-orphan.scope"],
            docker_state="failed",
        )
        self.assertEqual(code, 1)
        self.assertIn("cannot start containers", out)

    def test_a_slow_start_that_still_comes_up_is_not_a_failure(self):
        code, out, _ = self.run_script(
            times={"containerd.service": 300, "docker-orphan.scope": 150},
            scopes=["docker-orphan.scope"],
            start_fail=["docker.service"],
        )
        self.assertEqual(code, 0)
        self.assertIn("RECONCILED: 1 orphaned container scope(s)", out)


if __name__ == "__main__":
    unittest.main()
