#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import hashlib
import os
import sys
import tempfile
import urllib.request
from pathlib import Path

ARMOR_BEGIN = "-----BEGIN PGP PUBLIC KEY BLOCK-----"
ARMOR_END = "-----END PGP PUBLIC KEY BLOCK-----"
ARMOR_HEADER_SEPARATOR = ": "
CHECKSUM_PREFIX = "="
CRC24_INIT = 0xB704CE
CRC24_POLY = 0x1864CFB
PUBLIC_KEY_TAG = 6
SIGNATURE_TAG = 2
USER_ID_TAG = 13
PUBLIC_SUBKEY_TAG = 14
ALLOWED_TAGS = frozenset(
    {PUBLIC_KEY_TAG, SIGNATURE_TAG, USER_ID_TAG, PUBLIC_SUBKEY_TAG}
)
FINGERPRINT_VERSION = 4
DOWNLOAD_TIMEOUT = 60
KEY_MODE = 0o644


def crc24(data: bytes) -> int:
    """Args:
        data: the binary packets an armor carries.

    Returns:
        Their OpenPGP CRC-24 checksum.
    """
    crc = CRC24_INIT
    for byte in data:
        crc ^= byte << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= CRC24_POLY
    return crc & 0xFFFFFF


def armor_block(text: str) -> tuple[str, bytes]:
    """Args:
        text: the downloaded key file.

    Returns:
        The one armor block as the text to install, and the binary packets
        it carries.

    Raises:
        ValueError: the text is anything but exactly one public key block,
            or the block's checksum does not match its data.
    """
    lines = [line.strip() for line in text.strip().splitlines()]
    if (
        not lines
        or lines[0] != ARMOR_BEGIN
        or lines[-1] != ARMOR_END
        or lines.count(ARMOR_BEGIN) != 1
        or lines.count(ARMOR_END) != 1
    ):
        raise ValueError("the text is not exactly one ASCII-armored public key block")
    body = lines[1:-1]
    if "" not in body:
        raise ValueError("the armor has no blank line before its data")
    separator = body.index("")
    if any(ARMOR_HEADER_SEPARATOR not in header for header in body[:separator]):
        raise ValueError("the armor carries a malformed header line")
    data = body[separator + 1 :]
    checksum = data.pop() if data and data[-1].startswith(CHECKSUM_PREFIX) else None
    if not data or any(not line or line.startswith(CHECKSUM_PREFIX) for line in data):
        raise ValueError("the armor data holds an empty or stray line")
    payload = base64.b64decode("".join(data), validate=True)
    if checksum is not None and base64.b64decode(
        checksum[len(CHECKSUM_PREFIX) :], validate=True
    ) != crc24(payload).to_bytes(3, "big"):
        raise ValueError("the armor checksum does not match its data")
    return "\n".join(lines) + "\n", payload


def packets(data: bytes) -> list[tuple[int, bytes]]:
    """Args:
        data: binary OpenPGP packets.

    Returns:
        Each packet as its tag and body.

    Raises:
        ValueError: a header is malformed, uses a partial or indeterminate
            length, or runs past the end of the data.
    """
    found: list[tuple[int, bytes]] = []
    pos = 0
    while pos < len(data):
        header = data[pos]
        pos += 1
        if not header & 0x80:
            raise ValueError(f"byte {pos - 1} starts no OpenPGP packet")
        if header & 0x40:
            tag = header & 0x3F
            first = data[pos]
            if first < 192:
                length, pos = first, pos + 1
            elif first < 224:
                length, pos = ((first - 192) << 8) + data[pos + 1] + 192, pos + 2
            elif first == 255:
                length, pos = int.from_bytes(data[pos + 1 : pos + 5], "big"), pos + 5
            else:
                raise ValueError("partial packet lengths carry no key")
        else:
            tag = (header >> 2) & 0x0F
            size_type = header & 0x03
            if size_type == 3:
                raise ValueError("indeterminate packet lengths carry no key")
            size = 1 << size_type
            length, pos = int.from_bytes(data[pos : pos + size], "big"), pos + size
        if pos + length > len(data):
            raise ValueError("a packet runs past the end of the key")
        found.append((tag, data[pos : pos + length]))
        pos += length
    return found


def primary_fingerprints(payload: bytes) -> list[str]:
    """Args:
        payload: the binary packets of one key block.

    Returns:
        The upper-case hex fingerprint of every primary key in the packets.

    Raises:
        ValueError: the packets do not start with a public key, carry a tag
            outside ALLOWED_TAGS, or a primary key is not a version 4 key.
    """
    found = packets(payload)
    if not found or found[0][0] != PUBLIC_KEY_TAG:
        raise ValueError("the key does not start with a public key packet")
    fingerprints = []
    for tag, body in found:
        if tag not in ALLOWED_TAGS:
            raise ValueError(f"the key carries a packet with the refused tag {tag}")
        if tag != PUBLIC_KEY_TAG:
            continue
        if not body or body[0] != FINGERPRINT_VERSION:
            raise ValueError("only version 4 primary keys are supported")
        digest = hashlib.sha1(
            b"\x99" + len(body).to_bytes(2, "big") + body, usedforsecurity=False
        )
        fingerprints.append(digest.hexdigest().upper())
    return fingerprints


def verify(text: str, fingerprint: str) -> str:
    """Args:
        text: the downloaded key file.
        fingerprint: the one primary key fingerprint the block must hold.

    Returns:
        The verified armor block, the only text install writes.

    Raises:
        ValueError: the text is no single valid key block, or the block holds
            any other primary key, or none.
    """
    expected = fingerprint.replace(" ", "").upper()
    block, payload = armor_block(text)
    found = primary_fingerprints(payload)
    if found != [expected]:
        raise ValueError(
            f"the key holds the primary key(s) {found or 'none'}, "
            f"expected exactly {expected}"
        )
    return block


def install(text: str, dest: Path) -> bool:
    """Args:
        text: the block verify returned.
        dest: the keyring file apt reads.

    Returns:
        Whether the file changed.
    """
    if dest.is_file() and dest.read_text(encoding="utf-8") == text:
        dest.chmod(KEY_MODE)
        return False
    dest.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    handle, staged = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    Path(staged).chmod(KEY_MODE)
    Path(staged).replace(dest)
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--fingerprint", required=True)
    parser.add_argument("--dest", required=True, type=Path)
    args = parser.parse_args()
    if not args.url.startswith("https://"):
        print(f"[ERROR] {args.url} is no https URL.", file=sys.stderr)
        return 1
    with urllib.request.urlopen(args.url, timeout=DOWNLOAD_TIMEOUT) as response:  # noqa: S310 - main refuses any scheme but https above
        text = response.read().decode("utf-8")
    try:
        block = verify(text, args.fingerprint)
    except ValueError as exc:
        print(f"[ERROR] {args.url}: {exc}. Nothing was installed.", file=sys.stderr)
        return 1
    print(f"changed={int(install(block, args.dest))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
