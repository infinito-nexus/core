# covers: utils/github/app.py
from __future__ import annotations

import base64
import json
import unittest
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from utils.github.app import (
    CLIENT_ID,
    PAGE,
    PRIVATE_KEY,
    app_jwt,
    installed_repositories,
    paged,
    roles_app,
)


def _pem(key) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")


def _decode(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


class TestJwt(unittest.TestCase):
    def setUp(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def verify(self, token: str, key) -> None:
        header, payload, signature = token.split(".")
        key.public_key().verify(
            _decode(signature),
            f"{header}.{payload}".encode("ascii"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )

    def test_the_token_carries_the_client_and_a_short_window(self):
        token = app_jwt("Iv1.client", _pem(self.key), 1000)
        self.verify(token, self.key)
        claims = json.loads(_decode(token.split(".")[1]))
        self.assertEqual({"iat": 940, "exp": 1540, "iss": "Iv1.client"}, claims)

    def test_a_signature_of_another_key_fails(self):
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = app_jwt("Iv1.client", _pem(self.key), 1000)
        with self.assertRaises(InvalidSignature):
            self.verify(token, other)

    def test_a_non_rsa_key_is_refused(self):
        with self.assertRaises(TypeError):
            app_jwt("Iv1.client", _pem(ec.generate_private_key(ec.SECP256R1())), 1)

    def test_the_app_needs_both_secrets(self):
        self.assertIsNone(roles_app({CLIENT_ID: "Iv1.client"}, 1))
        app = roles_app({CLIENT_ID: "Iv1.client", PRIVATE_KEY: _pem(self.key)}, 1)
        self.assertEqual(3, len(app.token.split(".")))


class TestInstallations(unittest.TestCase):
    def test_paging_stops_at_the_first_short_page(self):
        pages = {1: [{}] * PAGE, 2: [{}] * 3, 3: [{}] * PAGE}
        self.assertEqual(PAGE + 3, len(paged(pages.__getitem__)))

    def test_every_repository_of_every_installation_is_listed(self):
        @dataclass(frozen=True)
        class Fake:
            token: str

            def get(self, path: str):
                if path.startswith("app/installations"):
                    return [{"id": 1}, {"id": 2}]
                names = {"t1": ["a/i8-role-x", "a/product"], "t2": ["b/i8-role-y"]}
                return {"repositories": [{"full_name": n} for n in names[self.token]]}

            def post(self, path: str, body: object):
                return {"token": f"t{path.split('/')[2]}"}

        repositories = installed_repositories(Fake("jwt"))
        self.assertEqual(
            {"a/i8-role-x": "t1", "a/product": "t1", "b/i8-role-y": "t2"},
            {slug: rest.token for slug, rest in repositories.items()},
        )


if __name__ == "__main__":
    unittest.main()
