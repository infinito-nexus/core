import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-virt-showroom/files/shell/script.sh"

IPTABLES_STUB = Path(__file__).parent / "fixtures" / "iptables.sh"
TOOLS = ("iptables", "ip6tables")

FORWARD_OUT = "-o showroombr0 -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT"
FORWARD_IN = "-i showroombr0 -j ACCEPT"
INSERTS = [f"-I DOCKER-USER {FORWARD_OUT}", f"-I DOCKER-USER {FORWARD_IN}"]


class TestDockerUserScript(unittest.TestCase):
    def run_script(self, *args, chain, present):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            log_dir = Path(tmp) / "calls"
            log_dir.mkdir()
            for tool in TOOLS:
                (bin_dir / tool).symlink_to(IPTABLES_STUB)
                (log_dir / tool).touch()
            proc = subprocess.run(
                ["bash", str(SCRIPT), "showroombr0", *args],
                check=False,
                env={
                    **os.environ,
                    "PATH": f"{bin_dir}:{os.environ['PATH']}",
                    "STUB_CALLS": str(log_dir),
                    "STUB_CHAIN": chain,
                    "STUB_PRESENT": present,
                },
                capture_output=True,
                text=True,
            )
            self.assertEqual(0, proc.returncode, proc.stderr)
            return {
                tool: (log_dir / tool)
                .read_text()  # nocheck: cache-read stub log written per run
                .splitlines()
                for tool in TOOLS
            }

    def inserts(self, calls):
        return [call for call in calls if call.startswith("-I ")]

    def test_a_host_without_docker_gets_no_rule(self):
        calls = self.run_script("ip6tables", chain="no", present="no")
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.assertEqual([], self.inserts(calls[tool]))

    def test_missing_rules_are_inserted_for_both_directions(self):
        calls = self.run_script(chain="yes", present="no")
        self.assertEqual(INSERTS, self.inserts(calls["iptables"]))

    def test_present_rules_are_not_inserted_twice(self):
        calls = self.run_script(chain="yes", present="yes")
        self.assertEqual([], self.inserts(calls["iptables"]))
        self.assertIn(f"-C DOCKER-USER {FORWARD_IN}", calls["iptables"])

    def test_an_ipv4_bridge_touches_no_ipv6_rule(self):
        calls = self.run_script(chain="yes", present="no")
        self.assertEqual([], calls["ip6tables"])

    def test_a_dual_stack_bridge_gets_the_same_rules_in_both_families(self):
        calls = self.run_script("ip6tables", chain="yes", present="no")
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.assertEqual(INSERTS, self.inserts(calls[tool]))


if __name__ == "__main__":
    unittest.main()
