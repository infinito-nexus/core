"""Derive the public half of a PEM private key.

{{ POLIS_PARTICIPANT_SIGNING_KEY | public_key_pem }}
->  -----BEGIN PUBLIC KEY-----
"""

from __future__ import annotations

from ansible.errors import AnsibleFilterError
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_pem_private_key,
)


def public_key_pem(private_key) -> str:
    """Return the public half of ``private_key`` as PEM.

    Args:
        private_key: an unencrypted private key in PEM form.
    """
    try:
        key = load_pem_private_key(str(private_key).encode("utf-8"), password=None)
    except (ValueError, TypeError) as error:
        raise AnsibleFilterError(
            "public_key_pem: the value is no unencrypted PEM private key"
        ) from error
    return (
        key.public_key()
        .public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )


class FilterModule:
    def filters(self):
        return {"public_key_pem": public_key_pem}
