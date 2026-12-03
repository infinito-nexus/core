from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ISSUER = "https://auth.example.org/realms/example"
JWKS_URL = f"{ISSUER}/protocol/openid-connect/certs"
NOW = 1_800_000_000.0


def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _integer(value: int) -> str:
    return encode(value.to_bytes((value.bit_length() + 7) // 8, "big"))


class Realm:
    """A realm signing key that issues tokens a verifier can check.

    Args:
        kid: the key id the realm publishes its key under.
    """

    def __init__(self, kid: str | None = None) -> None:
        self.kid = kid or secrets.token_hex(8)
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def jwks(self) -> dict:
        numbers = self.key.public_key().public_numbers()
        return {
            "keys": [
                {
                    "kty": "RSA",
                    "kid": self.kid,
                    "use": "sig",
                    "alg": "RS256",
                    "n": _integer(numbers.n),
                    "e": _integer(numbers.e),
                }
            ]
        }

    def public_pem(self) -> bytes:
        return self.key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )

    def token(
        self, claims: dict, header: dict | None = None, signer: str = "rsa"
    ) -> str:
        """
        Args:
            claims: the payload.
            header: replaces the RS256 header of this realm's key.
            signer: ``rsa`` signs with the realm key, ``hmac`` with its public
                key as HMAC secret, ``none`` leaves the signature empty.

        Returns:
            The compact serialized token.
        """
        head = header or {"alg": "RS256", "typ": "JWT", "kid": self.kid}
        signed = (
            f"{encode(json.dumps(head).encode())}.{encode(json.dumps(claims).encode())}"
        ).encode()
        if signer == "rsa":
            signature = self.key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
        elif signer == "hmac":
            signature = hmac.new(self.public_pem(), signed, hashlib.sha256).digest()
        else:
            signature = b""
        return f"{signed.decode()}.{encode(signature)}"


def claims(audience: str, azp: str, username: str = "biber", **overrides) -> dict:
    """
    Args:
        audience: one audience the token names next to ``account``.
        azp: the client the token was issued to.
        username: ``preferred_username``.
        overrides: claims added or replaced; a value of ``None`` drops it.

    Returns:
        Claims shaped like a Keycloak access token issued at ``NOW``.
    """
    base = {
        "iss": ISSUER,
        "aud": [audience, "account"],
        "exp": NOW + 300,
        "iat": NOW,
        "nbf": NOW,
        "typ": "Bearer",
        "azp": azp,
        "sub": f"id-{username}",
        "preferred_username": username,
        "groups": [],
    }
    base.update(overrides)
    return {key: value for key, value in base.items() if value is not None}
