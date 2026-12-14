from __future__ import annotations

import base64
import importlib.util
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "svc-virt-incus"
PIN = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})[
    "INCUS_ZABBLY"
]["fingerprint"]
KEY = read_text(str(Path(__file__).parent / "zabbly.asc"))

_SPEC = importlib.util.spec_from_file_location(
    "pinned_key", ROLE / "files" / "python" / "pinned_key.py"
)
PINNED_KEY = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(PINNED_KEY)
PAYLOAD = PINNED_KEY.armor_block(KEY)[1]


def _armor(payload: bytes) -> str:
    body = base64.b64encode(payload).decode()
    checksum = base64.b64encode(PINNED_KEY.crc24(payload).to_bytes(3, "big")).decode()
    return f"{PINNED_KEY.ARMOR_BEGIN}\n\n{body}\n={checksum}\n{PINNED_KEY.ARMOR_END}\n"


def _foreign_key() -> str:
    tampered = bytearray(PAYLOAD)
    tampered[20] ^= 0xFF
    return _armor(bytes(tampered))


def _packet(tag: int, body: bytes) -> bytes:
    return bytes([0xC0 | tag, 255]) + len(body).to_bytes(4, "big") + body


def _replace_line(text: str, predicate, replacement) -> str:
    lines = text.splitlines()
    index = next(i for i, line in enumerate(lines) if predicate(line))
    lines[index] = replacement(lines[index])
    return "\n".join(lines) + "\n"


class TestPinnedKey(unittest.TestCase):
    def test_the_role_pin_matches_the_zabbly_key(self):
        self.assertEqual(PINNED_KEY.primary_fingerprints(PAYLOAD), [PIN])
        self.assertEqual(PINNED_KEY.verify(KEY, PIN), KEY)

    def test_another_fingerprint_is_refused(self):
        with self.assertRaises(ValueError):
            PINNED_KEY.verify(KEY, "0" * 40)

    def test_a_second_primary_key_in_the_block_is_refused(self):
        with self.assertRaises(ValueError):
            PINNED_KEY.verify(_armor(PAYLOAD * 2), PIN)

    def test_a_second_armor_block_is_refused(self):
        self.assertNotEqual(
            PINNED_KEY.primary_fingerprints(PINNED_KEY.armor_block(_foreign_key())[1]),
            [PIN],
        )
        for text in (KEY + _foreign_key(), _foreign_key() + KEY):
            with self.assertRaises(ValueError):
                PINNED_KEY.verify(text, PIN)

    def test_a_secret_key_packet_inside_the_block_is_refused(self):
        foreign = bytearray(PINNED_KEY.packets(PAYLOAD)[0][1])
        foreign[20] ^= 0xFF
        with self.assertRaises(ValueError):
            PINNED_KEY.verify(_armor(PAYLOAD + _packet(5, bytes(foreign))), PIN)

    def test_an_unknown_packet_tag_is_refused(self):
        with self.assertRaises(ValueError):
            PINNED_KEY.verify(_armor(PAYLOAD + _packet(60, b"\x00" * 8)), PIN)

    def test_text_around_the_block_is_refused(self):
        for text in (KEY + "trailing\n", "leading\n" + KEY):
            with self.assertRaises(ValueError):
                PINNED_KEY.verify(text, PIN)

    def test_a_wrong_checksum_is_refused(self):
        wrong = _replace_line(KEY, lambda line: line.startswith("="), lambda _: "=AAAA")
        with self.assertRaises(ValueError):
            PINNED_KEY.verify(wrong, PIN)

    def test_data_that_no_longer_matches_its_checksum_is_refused(self):
        lines = KEY.splitlines()
        last = next(i for i, line in enumerate(lines) if line.startswith("=")) - 1
        lines[last] = ("B" if lines[last][0] == "A" else "A") + lines[last][1:]
        tampered = "\n".join(lines) + "\n"
        tampered_payload = base64.b64decode(
            "".join(lines[lines.index("") + 1 : last + 1])
        )
        self.assertEqual(PINNED_KEY.primary_fingerprints(tampered_payload), [PIN])
        with self.assertRaises(ValueError):
            PINNED_KEY.verify(tampered, PIN)

    def test_a_truncated_key_is_refused(self):
        with self.assertRaises(ValueError):
            PINNED_KEY.verify(_armor(PAYLOAD[:100]), PIN)

    def test_text_without_a_key_is_refused(self):
        with self.assertRaises(ValueError):
            PINNED_KEY.verify("<html>maintenance</html>", PIN)

    def test_install_writes_the_verified_block_once(self):
        block = PINNED_KEY.verify("\n\n" + KEY + "\n\n", PIN)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "keyrings" / "zabbly.asc"
            self.assertTrue(PINNED_KEY.install(block, dest))
            written = dest.read_text(encoding="utf-8")  # nocheck: cache-read (tempdir file this test just wrote)
            self.assertEqual(PINNED_KEY.verify(written, PIN), written)
            self.assertEqual(dest.stat().st_mode & 0o777, PINNED_KEY.KEY_MODE)
            self.assertFalse(PINNED_KEY.install(block, dest))


if __name__ == "__main__":
    unittest.main()
