# covers: utils/roles/db/faults/rounds.py
from __future__ import annotations

import signal
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.roles.db.faults.rounds import Round


class TestTheWordToAClient(unittest.TestCase):
    def test_it_needs_no_program_but_its_shell(self) -> None:
        one = mock.Mock()
        Round.finish(one, cut=False)
        _client, *command, last = one.tell.call_args.args
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "sh").symlink_to("/bin/sh")
            client = subprocess.Popen(["/bin/sleep", "30"])
            self.addCleanup(client.kill)
            subprocess.run(
                [*command, f"{last.removesuffix('1')}{client.pid}"],
                env={"PATH": folder},
                check=True,
            )
            self.assertEqual(-signal.SIGUSR1, client.wait(10))


if __name__ == "__main__":
    unittest.main()
