import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-jellyfin/files/shell/configure-auth.sh"


class TestConfigureAuthExtraction(unittest.TestCase):
    """One AuthenticateByName response must yield both the token and the user id.

    Authenticating twice with the fixed DeviceId in CLIENT_HDR makes Jellyfin
    revoke the first session, so the token from an earlier call is already dead
    when the password change presents it.
    """

    def setUp(self) -> None:
        self.source = read_text(str(SCRIPT))

    def test_the_script_keeps_exactly_one_authenticate_call_site_per_field(self):  # nocheck: test.text-presence -- counts auth call sites; the stubbed-server runs cover their use, not their number  # fmt: skip
        self.assertEqual(self.source.count("Users/AuthenticateByName"), 1)


if __name__ == "__main__":
    unittest.main()
