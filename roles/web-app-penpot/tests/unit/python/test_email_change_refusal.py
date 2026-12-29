import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text

TEMPLATE = (
    PROJECT_ROOT / "roles/web-app-penpot/templates/nginx/email_change_refusal.conf.j2"
)


def refused(path: str) -> bool:
    """Args:
        path: the path of a request to the Penpot address.

    Returns:
        Whether a regex location of the proxy refuses it.
    """
    patterns = re.findall(r"^location ~\* (\S+) \{", read_text(str(TEMPLATE)), re.M)
    return any(re.search(pattern, path, re.I) for pattern in patterns)


class TestEmailChangeRefusal(unittest.TestCase):
    def test_every_way_to_call_the_address_change_is_refused(self):
        for prefix in ("/api/main/methods", "/api/rpc/command", "/API/RPC/COMMAND"):
            for name in ("request-email-change", "Request-Email-Change/"):
                with self.subTest(path=f"{prefix}/{name}"):
                    self.assertTrue(refused(f"{prefix}/{name}"))

    def test_the_other_profile_calls_pass(self):
        for name in ("update-profile", "update-profile-password", "get-profile"):
            with self.subTest(name=name):
                self.assertFalse(refused(f"/api/main/methods/{name}"))


if __name__ == "__main__":
    unittest.main()
