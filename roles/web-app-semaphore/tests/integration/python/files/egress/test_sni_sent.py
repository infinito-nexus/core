from __future__ import annotations

import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT

SNI_SENT = PROJECT_ROOT / "roles/web-app-semaphore/files/shell/egress/sni_sent.sh"


class TestSniSent(unittest.TestCase):
    def test_only_a_client_hello_that_named_a_server_is_ok(self) -> None:
        result = subprocess.run(
            ["sh", str(SNI_SENT)],
            input="semaphore.example.org -\n- -\n-\n\nbao.example.org\n",
            capture_output=True,
            check=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.stdout.splitlines(), ["OK", "ERR", "ERR", "ERR", "OK"])


if __name__ == "__main__":
    unittest.main()
