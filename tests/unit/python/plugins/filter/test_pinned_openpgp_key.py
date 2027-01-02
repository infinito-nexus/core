# covers: plugins/filter/pinned_openpgp_key.py
import base64
import unittest

from ansible.errors import AnsibleFilterError

from plugins.filter.pinned_openpgp_key import FilterModule
from tests.utils.openpgp_keys import Keyring

BEGIN = "-----BEGIN PGP PUBLIC KEY BLOCK-----"
END = "-----END PGP PUBLIC KEY BLOCK-----"


def _armor(data, checksum=""):
    return f"{BEGIN}\n\n{base64.encodebytes(data).decode()}{checksum}{END}\n"


class TestPinnedOpenpgpKey(unittest.TestCase):
    """The keys are made by gpg, so its own fingerprints judge the filter."""

    @classmethod
    def setUpClass(cls):
        cls.keyring = Keyring(cls)
        cls.known = cls.keyring.make("Known Vendor <known@vendor.example>", "ed25519")
        cls.other = cls.keyring.make("Other Vendor <other@vendor.example>", "rsa2048")
        cls.pin = staticmethod(FilterModule().filters()["pinned_openpgp_key"])

    def _export(self, *fingerprints, armor=True):
        if armor:
            return self.keyring.export(*fingerprints)
        return self.keyring.gpg("--export", *fingerprints)

    def _refused(self, key_file, *words):
        with self.assertRaises(AnsibleFilterError) as caught:
            self.pin(key_file, self.known)
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_the_known_key_passes_unchanged(self):
        key_file = self._export(self.known)
        self.assertEqual(self.pin(key_file, self.known), key_file)

    def test_an_rsa_key_passes_too(self):
        key_file = self._export(self.other)
        self.assertEqual(self.pin(key_file, self.other), key_file)

    def test_the_known_key_passes_with_a_subkey(self):
        self.keyring.gpg(
            "--passphrase", "", "--quick-add-key", self.known, "ed25519", "sign", "0"
        )
        key_file = self._export(self.known)
        self.assertEqual(self.pin(key_file, self.known), key_file)

    def test_the_result_never_carries_the_vendors_own_armor(self):
        key_file = self._export(self.known)
        data = base64.b64encode(self._export(self.known, armor=False)).decode()
        for armor in (
            f"{BEGIN}\n\n{data}\n{END}\n",
            f"{BEGIN}\nComment: a header\n \t\n{data}\n{END}\n",
        ):
            with self.subTest(armor=armor):
                self.assertEqual(self.pin(armor, self.known), key_file)

    def test_a_block_that_does_not_match_its_checksum_is_refused(self):
        whole = self._export(self.known, armor=False)
        checksum = next(
            line for line in self._export(self.known).splitlines() if line[:1] == "="
        )
        self.assertEqual(
            self.pin(_armor(whole, f"{checksum}\n"), self.known),
            self._export(self.known),
        )
        damaged = whole[:-1] + bytes([whole[-1] ^ 1])
        self._refused(_armor(damaged, f"{checksum}\n"), "checksum")

    def test_a_wrong_key_is_refused_and_both_fingerprints_are_named(self):
        self._refused(self._export(self.other), self.known, self.other)

    def test_a_second_key_in_the_same_block_is_refused(self):
        key_file = self._export(self.known, self.other)
        self.assertEqual(key_file.count(BEGIN), 1)
        self._refused(key_file, self.known, self.other)

    def test_a_second_key_in_a_second_block_is_refused(self):
        key_file = self._export(self.known) + self._export(self.other)
        self.assertEqual(key_file.count(BEGIN), 2)
        self._refused(key_file, self.known, self.other)

    def test_the_known_key_twice_is_refused(self):
        self._refused(self._export(self.known) * 2)

    def test_text_around_the_block_never_reaches_the_result(self):
        key_file = self._export(self.known)
        wrapped = f"Key of the vendor\n{key_file}\nEnd of file\n"
        self.assertEqual(self.pin(wrapped, self.known), key_file)

    def test_windows_line_ends_pass(self):
        key_file = self._export(self.known)
        self.assertEqual(self.pin(key_file.replace("\n", "\r\n"), self.known), key_file)

    def test_a_private_key_block_beside_the_known_key_is_refused(self):
        private = self.keyring.gpg(
            "--armor", "--passphrase", "", "--export-secret-keys", self.other
        ).decode()
        self._refused(self._export(self.known) + private, "no public key")

    def test_a_secret_key_packet_inside_a_public_block_is_refused(self):
        secret = self.keyring.gpg(
            "--passphrase", "", "--export-secret-keys", self.other
        )
        self._refused(
            _armor(self._export(self.known, armor=False) + secret), "with tag 5"
        )

    def test_an_unfinished_second_block_is_refused(self):
        unfinished = self._export(self.other).replace(END, "")
        self._refused(self._export(self.known) + unfinished, "no public key")

    def test_a_truncated_key_is_refused(self):
        whole = self._export(self.known, armor=False)
        self._refused(_armor(whole[:-1]), "truncated")
        self._refused(_armor(whole[:1]), "truncated")

    def test_bytes_after_the_key_are_refused(self):
        whole = self._export(self.known, armor=False)
        self._refused(_armor(whole + b"\x00"), "no OpenPGP packet")

    def test_a_block_without_a_primary_key_first_is_refused(self):
        user_id = b"\xb4\x05other"
        self._refused(
            _armor(user_id + self._export(self.known, armor=False)),
            "before its primary key",
        )

    def test_a_primary_key_of_another_version_is_refused(self):
        self._refused(_armor(b"\xc6\x02\x06\x00"), "not version 4")

    def test_lengths_that_hide_what_follows_are_refused(self):
        self._refused(_armor(b"\x9b\x04"), "indeterminate")
        self._refused(_armor(b"\xc6\xe1\x04"), "partial")

    def test_a_file_that_is_no_key_is_refused(self):
        for key_file in ("", "<html>404</html>", f"{BEGIN}\n\n{END}\n"):
            with self.subTest(key_file=key_file):
                self._refused(key_file, "no armored public key block")

    def test_padding_inside_the_block_is_refused(self):
        self._refused(f"{BEGIN}\n\nxg==\nxg==\n{END}\n", "no base64")

    def test_a_shortened_fingerprint_never_matches(self):
        key_file = self._export(self.known)
        for fingerprint in ("", self.known[-16:], self.known.lower()):
            with (
                self.subTest(fingerprint=fingerprint),
                self.assertRaises(AnsibleFilterError),
            ):
                self.pin(key_file, fingerprint)


if __name__ == "__main__":
    unittest.main()
