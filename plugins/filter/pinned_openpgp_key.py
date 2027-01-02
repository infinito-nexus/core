"""Accept a downloaded OpenPGP key file only when it holds the one known key."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
from typing import TYPE_CHECKING

from ansible.errors import AnsibleFilterError

if TYPE_CHECKING:
    from collections.abc import Iterator

ARMOR_BEGIN = "-----BEGIN PGP"
ARMORED_KEY = re.compile(
    r"^-----BEGIN PGP PUBLIC KEY BLOCK-----[ \t]*\n"
    r"(?:[A-Za-z]+: [^\n]*\n)*"
    r"[ \t]*\n"
    r"(?P<data>(?:[A-Za-z0-9+/]+={0,2}[ \t]*\n)+)"
    r"(?:=(?P<checksum>[A-Za-z0-9+/]{4})[ \t]*\n)?"
    r"-----END PGP PUBLIC KEY BLOCK-----",
    re.MULTILINE,
)

SIGNATURE = 2
PRIMARY_KEY = 6
USER_ID = 13
SUBKEY = 14
USER_ATTRIBUTE = 17
KEY_FILE_TAGS = frozenset({SIGNATURE, PRIMARY_KEY, USER_ID, SUBKEY, USER_ATTRIBUTE})

MAX_V4_KEY_BYTES = 0xFFFF

ARMOR_COLUMNS = 64
CRC24_START = 0xB704CE
CRC24_POLYNOMIAL = 0x1864CFB


class _UnreadableKeyError(ValueError):
    pass


def _old_format(first: int, data: bytes, at: int) -> tuple[int, int, int]:
    size = {0: 1, 1: 2, 2: 4}.get(first & 0x03)
    if size is None:
        raise _UnreadableKeyError("a packet of indeterminate length")
    body = at + 1 + size
    return (first >> 2) & 0x0F, body, int.from_bytes(data[at + 1 : body], "big")


def _new_format(first: int, data: bytes, at: int) -> tuple[int, int, int]:
    tag, octet = first & 0x3F, data[at + 1]
    if octet < 192:
        return tag, at + 2, octet
    if octet < 224:
        return tag, at + 3, ((octet - 192) << 8) + data[at + 2] + 192
    if octet == 255:
        return tag, at + 6, int.from_bytes(data[at + 2 : at + 6], "big")
    raise _UnreadableKeyError("a packet of partial length")


def _packets(data: bytes) -> Iterator[tuple[int, bytes]]:
    at = 0
    while at < len(data):
        first = data[at]
        if not first & 0x80:
            raise _UnreadableKeyError("bytes that are no OpenPGP packet")
        read = _new_format if first & 0x40 else _old_format
        try:
            tag, body, length = read(first, data, at)
        except IndexError as error:
            raise _UnreadableKeyError("a truncated packet") from error
        at = body + length
        if at > len(data):
            raise _UnreadableKeyError("a truncated packet")
        yield tag, data[body:at]


def _v4_fingerprint(key: bytes) -> str:
    if key[:1] != b"\x04" or len(key) > MAX_V4_KEY_BYTES:
        raise _UnreadableKeyError("a primary key that is not version 4")
    framed = b"\x99" + len(key).to_bytes(2, "big") + key
    return hashlib.sha1(framed).hexdigest().upper()  # noqa: S324 - RFC 9580 defines a version 4 fingerprint as SHA-1


def _primary_fingerprints(data: bytes) -> list[str]:
    fingerprints = []
    for tag, body in _packets(data):
        if tag not in KEY_FILE_TAGS:
            raise _UnreadableKeyError(f"a packet with tag {tag}")
        if tag == PRIMARY_KEY:
            fingerprints.append(_v4_fingerprint(body))
        elif not fingerprints:
            raise _UnreadableKeyError("a packet before its primary key")
    return fingerprints


def _blocks(text: str) -> list[re.Match[str]]:
    blocks = list(ARMORED_KEY.finditer(text))
    if not blocks:
        raise _UnreadableKeyError("no armored public key block")
    if text.count(ARMOR_BEGIN) != len(blocks):
        raise _UnreadableKeyError("an armored block that is no public key")
    return blocks


def _checksum(data: bytes) -> str:
    crc = CRC24_START
    for octet in data:
        crc ^= octet << 16
        for _bit in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= CRC24_POLYNOMIAL
    return base64.b64encode(crc.to_bytes(3, "big")).decode("ascii")


def _decode(block: re.Match[str]) -> bytes:
    try:
        data = base64.b64decode("".join(block["data"].split()), validate=True)
    except binascii.Error as error:
        raise _UnreadableKeyError("a block that is no base64") from error
    if block["checksum"] not in (None, _checksum(data)):
        raise _UnreadableKeyError("a block whose checksum does not match")
    return data


def _armored(data: bytes) -> str:
    text = base64.b64encode(data).decode("ascii")
    lines = [text[at : at + ARMOR_COLUMNS] for at in range(0, len(text), ARMOR_COLUMNS)]
    return "\n".join(
        [
            "-----BEGIN PGP PUBLIC KEY BLOCK-----",
            "",
            *lines,
            f"={_checksum(data)}",
            "-----END PGP PUBLIC KEY BLOCK-----",
            "",
        ]
    )


def pinned_openpgp_key(key_file: str, fingerprint: str) -> str:
    """
    Args:
        key_file: the text of the downloaded, ASCII-armored key file.
        fingerprint: the known version 4 fingerprint of the primary key, as
            40 upper-case hex digits.

    Returns:
        the checked packets in an armor of their own. The vendor's armor is not
        passed on, because gpg reads some armors differently: it cuts a line
        after 19998 characters, which can bring a hidden key to light.

    Raises:
        AnsibleFilterError: the file cannot be read in full, holds no primary
            key with that fingerprint, or holds a further primary key.
    """
    text = key_file.replace("\r\n", "\n")
    try:
        data = [_decode(block) for block in _blocks(text)]
        found = [primary for part in data for primary in _primary_fingerprints(part)]
    except _UnreadableKeyError as error:
        raise AnsibleFilterError(
            f"pinned_openpgp_key: the key file holds {error}, expected only the "
            f"key {fingerprint}"
        ) from error
    if found != [fingerprint]:
        raise AnsibleFilterError(
            f"pinned_openpgp_key: the key file holds the primary keys "
            f"{', '.join(found)}, expected only {fingerprint}"
        )
    return _armored(b"".join(data))


class FilterModule:
    def filters(self):
        return {"pinned_openpgp_key": pinned_openpgp_key}
