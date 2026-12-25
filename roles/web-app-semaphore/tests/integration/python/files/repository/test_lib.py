from __future__ import annotations

import unittest

from .._script_shims import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    HOST,
    HOST_KEY,
)
from ._recorded_task import SCRIPTS_DIR, RecordedTask

NO_KEY = "The agent has no identities."


class LibraryCase(unittest.TestCase):
    def setUp(self):
        self.task = RecordedTask(self, ("ssh-add",))

    def library(self, call, env):
        """Args:
        call: the bash line that calls a function of ``lib.sh``.
        env: the variables the function reads.

        Returns:
            The completed call, as a script that sources ``lib.sh`` makes it.
        """
        script = self.task.bin / "caller.sh"
        script.write_text(
            f"set -euo pipefail\nSCRIPT=caller.sh\n"
            f'source "{SCRIPTS_DIR}/lib.sh"\n{call}\n',
            encoding="utf-8",
        )
        return self.task.run(script, env)


class PinnedHostTests(LibraryCase):
    def test_an_ipv6_host_is_found_behind_its_brackets(self):
        env = {
            "HOST": "2001:db8::10",
            "WORKSPACE_TARGETS": f"{HOST}:22,[2001:db8::10]:2222",
        }
        done = self.library("require_target_host", env)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_part_of_a_pinned_host_is_no_target(self):
        for part in (HOST[:-1], HOST[1:]):
            with self.subTest(part):
                done = self.library(
                    "require_target_host",
                    {"HOST": part, "WORKSPACE_TARGETS": f"{HOST}:22"},
                )
                self.assertIn(f"caller.sh: HOST {part} is not the host", done.stderr)
                self.assertEqual(done.returncode, 2, done.stderr)

    def test_a_host_key_of_two_lines_pins_nothing(self):
        env = {"HOST": HOST, "HOST_KEY": f"{HOST_KEY}\nother.example {HOST_KEY}"}
        done = self.library("pin_host_key .", env)
        self.assertIn("caller.sh: HOST_KEY is malformed", done.stderr)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertFalse((self.task.checkout / "known_hosts").exists())


class AgentKeyTests(LibraryCase):
    def write_key(self, listing):
        """Args:
        listing: what ``ssh-add -L`` prints.

        Returns:
            The completed ``write_agent_key``.
        """
        self.task.stand_in("ssh-add", f"cat <<'KEYS'\n{listing}\nKEYS\n")
        return self.library("write_agent_key agent.pub", {})

    def test_the_one_key_of_the_agent_is_written_without_its_comment(self):
        done = self.write_key(f"{HOST_KEY} deploy key of one.example")
        self.assertEqual(done.returncode, 0, done.stderr)
        written = self.task.checkout / "agent.pub"
        self.assertEqual(
            written.read_text(encoding="utf-8"),  # nocheck: cache-read tempdir
            f"{HOST_KEY}\n",
        )

    def test_an_agent_without_exactly_one_key_writes_none(self):
        for case, listing, refusal in (
            ("empty", NO_KEY, "holds no OpenSSH key line"),
            ("two keys", f"{HOST_KEY} a\n{HOST_KEY} b", "holds 2 keys"),
        ):
            with self.subTest(case):
                done = self.write_key(listing)
                self.assertIn(f"caller.sh: the task agent {refusal}", done.stderr)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertFalse((self.task.checkout / "agent.pub").exists())


if __name__ == "__main__":
    unittest.main()
