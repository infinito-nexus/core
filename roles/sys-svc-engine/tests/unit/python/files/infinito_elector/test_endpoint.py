from __future__ import annotations

import unittest

from infinito_elector_src.endpoint import Endpoint


class TestEndpoint(unittest.TestCase):
    def test_an_endpoint_that_cannot_withdraw_is_refused(self) -> None:
        class OnlyAnnounces(Endpoint):
            def announce(self) -> None:
                return

        with self.assertRaises(TypeError):
            OnlyAnnounces()


if __name__ == "__main__":
    unittest.main()
