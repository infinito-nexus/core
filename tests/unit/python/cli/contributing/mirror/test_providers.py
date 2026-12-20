# covers: compose.yml compose/infra.yml default.env meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
from __future__ import annotations

import unittest
from itertools import chain
from unittest.mock import patch

from cli.contributing.mirror.providers import GHCRProvider
from utils import PROJECT_ROOT
from utils.docker.image.discovery import ImageRef, iter_role_images, iter_runner_images
from utils.docker.image.pin import is_digest

from . import DIGEST_REFERENCE, NODE, NODE_MIRROR


class TestGHCRProviderImageBase(unittest.TestCase):
    def setUp(self) -> None:
        self.image = ImageRef(
            role="web-app-nextcloud",
            service="app",
            name="nextcloud",
            version="31.0.0",
            source="docker.io/library/nextcloud:31.0.0",
            registry="docker.io",
        )

    def test_image_base_simple(self) -> None:
        provider = GHCRProvider("acme", "myrepo")
        self.assertEqual(
            provider.image_base(self.image),
            "ghcr.io/acme/myrepo/mirror/docker.io/nextcloud",
        )

    def test_image_base_with_slash_in_name(self) -> None:
        image = ImageRef(
            role="web-app-foo",
            service="svc",
            name="foo/bar",
            version="1.0",
            source="docker.io/foo/bar:1.0",
            registry="docker.io",
        )
        provider = GHCRProvider("acme", "myrepo")
        self.assertEqual(
            provider.image_base(image),
            "ghcr.io/acme/myrepo/mirror/docker.io/foo/bar",
        )

    def test_image_base_quay(self) -> None:
        image = ImageRef(
            role="web-app-keycloak",
            service="app",
            name="keycloak/keycloak",
            version="latest",
            source="quay.io/keycloak/keycloak:latest",
            registry="quay.io",
        )
        provider = GHCRProvider("acme", "myrepo")
        self.assertEqual(
            provider.image_base(image),
            "ghcr.io/acme/myrepo/mirror/quay.io/keycloak/keycloak",
        )

    def test_namespace_and_repository_are_lowercased(self) -> None:
        provider = GHCRProvider("ACME", "MyRepo")
        self.assertEqual(provider.namespace, "acme")
        self.assertEqual(provider.repository, "myrepo")


class TestGHCRProviderIsStale(unittest.TestCase):
    UPSTREAM = "docker.io/roundcube/roundcubemail"
    MIRROR = "ghcr.io/acme/myrepo/mirror/docker.io/roundcube/roundcubemail"

    def setUp(self) -> None:
        self.image = ImageRef(
            role="web-app-stalwart",
            service="webmail",
            name="roundcube/roundcubemail",
            version="1.7.5-apache",
            source="docker.io/roundcube/roundcubemail:1.7.5-apache",
            registry="docker.io",
        )
        self.provider = GHCRProvider("acme", "myrepo")

    def _is_stale(self, digests: dict) -> bool:
        def fake(image: str, reference: str) -> str | None:
            self.assertEqual(reference, "1.7.5-apache")
            return digests[image]

        with patch(
            "cli.contributing.mirror.providers.manifest_digest", side_effect=fake
        ):
            return self.provider.is_stale(self.image)

    def test_upstream_repushed_tag_makes_the_copy_stale(self) -> None:
        self.assertTrue(
            self._is_stale({self.UPSTREAM: "sha256:new", self.MIRROR: "sha256:old"})
        )

    def test_matching_digests_are_current(self) -> None:
        self.assertFalse(
            self._is_stale({self.UPSTREAM: "sha256:same", self.MIRROR: "sha256:same"})
        )

    def test_indeterminate_upstream_counts_as_current(self) -> None:
        self.assertFalse(
            self._is_stale({self.UPSTREAM: None, self.MIRROR: "sha256:old"})
        )

    def test_indeterminate_mirror_counts_as_current(self) -> None:
        self.assertFalse(
            self._is_stale({self.UPSTREAM: "sha256:new", self.MIRROR: None})
        )


class TestGHCRProviderImageRef(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = GHCRProvider("acme", "myrepo")

    def test_every_tag_pin_of_the_repository_keeps_its_mirror_reference(self) -> None:
        refs = [
            ref
            for ref in chain(
                iter_role_images(PROJECT_ROOT), iter_runner_images(PROJECT_ROOT)
            )
            if not is_digest(ref.version)
        ]
        self.assertGreater(len(refs), 100)
        for ref in refs:
            with self.subTest(ref=ref.source):
                self.assertEqual(
                    self.provider.image_ref(ref),
                    f"{self.provider.image_base(ref)}:{ref.version}",
                )

    def test_a_digest_pin_is_copied_to_its_digest_reference(self) -> None:
        with patch("cli.contributing.mirror.providers.subprocess.run") as run:
            self.provider.mirror(NODE)

        source, dest = run.call_args.args[0][-2:]
        self.assertEqual(source, f"docker://{NODE.source}")
        self.assertEqual(dest, f"docker://{NODE_MIRROR}")
        self.assertRegex(dest.removeprefix("docker://"), DIGEST_REFERENCE)

    def test_a_digest_pin_is_probed_at_its_digest_reference(self) -> None:
        with patch("cli.contributing.mirror.providers.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertTrue(self.provider.tag_exists(NODE))

        self.assertEqual(
            run.call_args.args[0],
            ["skopeo", "inspect", "--raw", f"docker://{NODE_MIRROR}"],
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
