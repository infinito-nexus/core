from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml

SAMPLER = (
    PROJECT_ROOT / "scripts" / "tests" / "deploy" / "ci" / "host-metrics-sampler.sh"
)
WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "call-test-deploy.yml"

STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z ")

MEMINFO = (
    "MemTotal:       16384000 kB\n"
    "MemFree:          512000 kB\n"
    "MemAvailable:    4096000 kB\n"
    "SwapCached:        20000 kB\n"
    "SwapTotal:      16777212 kB\n"
    "SwapFree:        9647000 kB\n"
)
LOADAVG = "3.20 2.90 2.10 5/812 45678\n"
CPU_PRESSURE = (
    "some avg10=12.50 avg60=8.00 avg300=4.00 total=123456\n"
    "full avg10=0.00 avg60=0.00 avg300=0.00 total=0\n"
)
MEMORY_PRESSURE = (
    "some avg10=30.10 avg60=22.40 avg300=10.00 total=999\n"
    "full avg10=18.20 avg60=11.00 avg300=5.00 total=555\n"
)
PS_ROWS = [
    "  812 2345678 dockerd",
    " 1001 1800000 beam.smp",
    " 1002 1500000 gunicorn: maste",
    " 1003 1400000 node --passwor",
    " 1004 1300000 mariadbd",
    " 1005 1200000 php-fpm8.3",
    " 1006 1100000 java",
    " 1007 1000000 containerd-shim",
    " 1008  900000 python3",
    " 1009  800000 redis-server",
    " 1010  700000 nginx",
    " 1011  600000 sshd",
]
ASKED = "https://forge.test"
DF_ROWS = [
    "Filesystem 1048576-blocks  Used Available Capacity Mounted on",
    "/dev/sda1         147948 62000     85948      42% /",
    "/dev/sdb1          71000  4000     67000       6% /mnt",
]
ANSWERED = "curl_exit=0 http=200 dns_s=0.004 connect_s=0.012 total_s=0.061"
CUT_OFF = "curl_exit=28 http=000 dns_s=0.000 connect_s=0.000 total_s=10.001"


def _stub(stub_dir: Path, name: str, body: str) -> None:
    stub = stub_dir / name
    stub.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    stub.chmod(0o755)


def _stub_path(
    tmp: str, *, network: str = ANSWERED, disks: list[str] = DF_ROWS
) -> dict[str, str]:
    """Args:
        tmp: directory the stubs are written below.
        network: what curl reports about the one request of a sample.
        disks: the rows df prints for the filesystems it is asked for.

    Returns:
        the environment that finds the stubs first.
    """
    stub_dir = Path(tmp) / "bin"
    stub_dir.mkdir()
    _stub(
        stub_dir,
        "ps",
        "printf 'ps-argv:%s\\n' \"$*\" >&2\n"
        "printf '%s\\n' " + " ".join(f"'{row}'" for row in PS_ROWS) + "\n",
    )
    _stub(stub_dir, "sleep", 'kill -TERM "$PPID"\n')
    _stub(
        stub_dir, "df", "printf '%s\\n' " + " ".join(f"'{row}'" for row in disks) + "\n"
    )
    _stub(
        stub_dir,
        "curl",
        f"printf 'curl-argv:%s\\n' \"$*\" >&2\nprintf ' %s' '{network}'\nexit 28\n",
    )
    return {
        **os.environ,
        "GITHUB_SERVER_URL": ASKED,
        "PATH": f"{stub_dir}{os.pathsep}{os.environ['PATH']}",
    }


def _sample(pipeline: str, **host) -> tuple[list[str], str]:
    """Args:
        pipeline: shell text that calls the functions of the sampler.
        host: what the stubs of :func:`_stub_path` answer.

    Returns:
        the lines on stdout and the text on stderr.
    """
    with tempfile.TemporaryDirectory() as tmp:
        proc_root = Path(tmp) / "proc"
        (proc_root / "pressure").mkdir(parents=True)
        (proc_root / "meminfo").write_text(MEMINFO, encoding="utf-8")
        (proc_root / "loadavg").write_text(LOADAVG, encoding="utf-8")
        (proc_root / "pressure" / "cpu").write_text(CPU_PRESSURE, encoding="utf-8")
        (proc_root / "pressure" / "memory").write_text(
            MEMORY_PRESSURE, encoding="utf-8"
        )
        proc = subprocess.run(
            [
                "sh",
                "-c",
                f'HOST_METRICS_SAMPLER_LIB=1 . "$1" && {pipeline}',
                "sh",
                str(SAMPLER),
                str(proc_root),
                ASKED,
            ],
            capture_output=True,
            text=True,
            check=True,
            env=_stub_path(tmp, **host),
        )
    return proc.stdout.splitlines(), proc.stderr


class SampleBlockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.lines, cls.stderr = _sample('sample_once "$2" "$3"')

    def test_every_line_opens_with_one_shared_utc_stamp(self) -> None:
        stamps = {line[:21] for line in self.lines}
        self.assertEqual(len(stamps), 1, self.lines)
        for line in self.lines:
            self.assertRegex(line, STAMP)

    def _body(self) -> list[str]:
        return [STAMP.sub("", line) for line in self.lines]

    def test_memory_and_swap_come_from_meminfo_in_kb(self) -> None:
        self.assertEqual(
            self._body()[0],
            "mem MemTotal_kB=16384000 MemAvailable_kB=4096000 "
            "SwapTotal_kB=16777212 SwapFree_kB=9647000",
        )

    def test_load_carries_the_three_averages_and_the_task_counts(self) -> None:
        self.assertEqual(self._body()[1], "load 3.20 2.90 2.10 5/812")

    def test_pressure_carries_some_and_full_avg10_and_avg60(self) -> None:
        self.assertEqual(
            self._body()[2:5],
            [
                "psi cpu some avg10=12.50 avg60=8.00 full avg10=0.00 avg60=0.00",
                "psi memory some avg10=30.10 avg60=22.40 full avg10=18.20 avg60=11.00",
                "psi io unavailable",
            ],
        )

    def test_the_free_disk_and_the_network_check_have_a_line_each(self) -> None:
        self.assertEqual(
            self._body()[5:7],
            ["disk /_free_MiB=85948 /mnt_free_MiB=67000", f"net {ANSWERED}"],
        )

    def test_a_filesystem_both_paths_lie_on_counts_once(self) -> None:
        lines, _ = _sample(
            'sample_once "$2" "$3"', disks=[DF_ROWS[0], DF_ROWS[1], DF_ROWS[1]]
        )
        self.assertEqual(STAMP.sub("", lines[5]), "disk /_free_MiB=85948")

    def test_the_network_check_ends_by_itself(self) -> None:
        (asked,) = [
            line for line in self.stderr.splitlines() if line.startswith("curl-argv:")
        ]
        self.assertRegex(asked, r" --max-time [1-9]\d* ")
        self.assertTrue(asked.endswith(ASKED), asked)

    def test_the_ten_largest_processes_follow_with_pid_rss_and_exe(self) -> None:
        self.assertEqual(
            self._body()[7:],
            [
                "top pid=812 rss_kB=2345678 exe=dockerd",
                "top pid=1001 rss_kB=1800000 exe=beam.smp",
                "top pid=1002 rss_kB=1500000 exe=gunicorn",
                "top pid=1003 rss_kB=1400000 exe=node",
                "top pid=1004 rss_kB=1300000 exe=mariadbd",
                "top pid=1005 rss_kB=1200000 exe=php-fpm8.3",
                "top pid=1006 rss_kB=1100000 exe=java",
                "top pid=1007 rss_kB=1000000 exe=containerd-shim",
                "top pid=1008 rss_kB=900000 exe=python3",
                "top pid=1009 rss_kB=800000 exe=redis-server",
            ],
        )

    def test_ps_is_asked_for_pid_rss_and_comm_only(self) -> None:
        self.assertEqual(
            [line for line in self.stderr.splitlines() if line.startswith("ps-argv:")],
            ["ps-argv:-eo pid=,rss=,comm= --sort=-rss"],
        )


class SummaryLineTests(unittest.TestCase):
    def test_one_line_carries_every_figure_a_lost_runner_leaves_behind(self) -> None:
        for network in (ANSWERED, CUT_OFF):
            with self.subTest(network=network):
                lines, _ = _sample(
                    'sample_once "$2" "$3" | summary_line', network=network
                )
                self.assertEqual(len(lines), 1, lines)
                self.assertRegex(lines[0], STAMP)
                self.assertEqual(
                    STAMP.sub("", lines[0]),
                    "host-metrics mem MemTotal_kB=16384000 MemAvailable_kB=4096000 "
                    "SwapTotal_kB=16777212 SwapFree_kB=9647000 "
                    "load 3.20 2.90 2.10 5/812 "
                    "psi memory some avg10=30.10 avg60=22.40 full avg10=18.20 avg60=11.00 "
                    "disk /_free_MiB=85948 /mnt_free_MiB=67000 "
                    f"net {network} "
                    "top_rss_kB dockerd=2345678 beam.smp=1800000 gunicorn=1500000",
                )


class SamplerLoopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "rescue" / "host-metrics.log"
            proc = subprocess.run(
                ["sh", str(SAMPLER), str(log)],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
                env=_stub_path(tmp),
            )
            cls.stdout = proc.stdout.splitlines()
            cls.block = read_text(str(log)).splitlines()

    def test_stdout_streams_exactly_one_summary_line_per_sample(self) -> None:
        self.assertEqual(len(self.stdout), 1, self.stdout)
        self.assertRegex(
            self.stdout[0],
            STAMP.pattern + r"host-metrics mem MemTotal_kB=\d+ .* psi memory .* "
            r"top_rss_kB dockerd=2345678 beam\.smp=1800000 gunicorn=1500000$",
        )

    def test_the_log_file_keeps_the_full_block_without_the_summary(self) -> None:
        self.assertEqual(
            [STAMP.sub("", line).split(" ")[0] for line in self.block],
            ["mem", "load", "psi", "psi", "psi", "disk", "net"] + ["top"] * 10,
        )


class WorkflowWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        workflow = load_yaml(str(WORKFLOW))
        cls.steps = workflow["jobs"]["deploy"]["steps"]
        cls.runs = [str(step.get("run", "")) for step in cls.steps]
        cls.sampler = next(
            i for i, run in enumerate(cls.runs) if "host-metrics-sampler.sh" in run
        )

    def _index(self, needle: str) -> int:
        return next(i for i, run in enumerate(self.runs) if needle in run)

    def _run_prelude(self, needle: str, tail: str) -> subprocess.CompletedProcess:
        lines = self.runs[self._index(needle)].splitlines()
        prelude = [line for line in lines if needle not in line]
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "host-metrics-live.log").write_text(
                "stamp host-metrics mem MemAvailable_kB=1\n", encoding="utf-8"
            )
            return subprocess.run(
                [
                    "bash",
                    "--noprofile",
                    "--norc",
                    "-eo",
                    "pipefail",
                    "-c",
                    "\n".join([*prelude, "sleep 1", tail]),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
                env={**os.environ, "RUNNER_TEMP": tmp},
            )

    def test_both_deploy_steps_stream_the_live_summary(self) -> None:
        for needle in ("00_one.sh", "ci/all.sh"):
            with self.subTest(step=needle):
                proc = self._run_prelude(needle, "true | tee /dev/null")
                self.assertIn("host-metrics mem MemAvailable_kB=1", proc.stdout)

    def test_the_streaming_tail_never_changes_the_step_exit_status(self) -> None:
        cases = {
            "green": ("true | tee /dev/null", 0),
            "red": ("false | tee /dev/null", 1),
            "green, tail gone": ('kill "$!"\nwait "$!" || true\ntrue', 0),
            "red, tail gone": ('kill "$!"\nwait "$!" || true\nfalse', 1),
        }
        for needle in ("00_one.sh", "ci/all.sh"):
            for name, (tail, expected) in cases.items():
                with self.subTest(step=needle, case=name):
                    proc = self._run_prelude(needle, tail)
                    self.assertEqual(proc.returncode, expected, proc.stderr)


if __name__ == "__main__":
    unittest.main()
