# covers: meta/categories.yml meta/distros.yml roles/svc-prx-openresty/vars/main.yml
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.meta.ci.pins import HOST, Pins, host_image, pins, unprefixed, upstream
from utils.roles.mapping import ROLE_FILE_META_SERVICES

PREFIX = "mirror"
NGINX = "docker.io/library/nginx:1.31-alpine"
MIRROR_NGINX = "ghcr.io/infinito-nexus/core/mirror/docker.io/nginx:1.31-alpine"
LOCAL = "openresty_custom:1.31.8.1-alpine"
LOCAL_BASE = "docker.io/openresty/openresty:1.31.8.1-alpine"
PINS = Pins(sources=frozenset({NGINX, LOCAL_BASE}), bases={LOCAL: (LOCAL_BASE,)})
NODE = "web-app-x-swarm-mgr-01:5000"
ROLE = "svc-prx-openresty"
DIGEST = "sha256:" + "a" * 64
MIRROR = "ghcr.io/infinito-nexus/core/mirror"
LIBRETRANSLATE = "docker.io/libretranslate/libretranslate"


def scanned(text, role=ROLE):
    with tempfile.TemporaryDirectory() as root:
        roles = Path(root) / "roles"
        services = roles / role / ROLE_FILE_META_SERVICES
        services.parent.mkdir(parents=True)
        services.write_text(text, encoding="utf-8")
        return pins(roles)


class TestCurrent(unittest.TestCase):
    def test_a_pinned_source_is_current(self):
        self.assertTrue(PINS.current(NGINX))

    def test_a_local_build_tag_is_current(self):
        self.assertTrue(Pins(frozenset(), {LOCAL: ()}).current(LOCAL))

    def test_negative_control_an_unknown_image_is_not_current(self):
        self.assertFalse(PINS.current("docker.io/library/nginx:1.30-alpine"))

    def test_negative_control_a_base_counts_only_through_its_own_pin(self):
        self.assertFalse(Pins(frozenset(), {LOCAL: (LOCAL_BASE,)}).current(LOCAL_BASE))


class TestPins(unittest.TestCase):
    def setUp(self):
        pins.cache_clear()

    def test_a_short_image_is_pinned_under_its_pull_reference(self):
        pinned = scanned("redis:\n  image: redis\n  version: '8'\n")
        self.assertEqual(pinned.sources, frozenset({"docker.io/library/redis:8"}))

    def test_an_image_below_an_entity_is_pinned_too(self):
        pinned = scanned(
            "cache:\n  flavor: x\n  proxy:\n    image: redis\n    version: '8'\n"
        )
        self.assertEqual(pinned.sources, frozenset({"docker.io/library/redis:8"}))

    def test_a_custom_build_is_keyed_by_its_tag_and_maps_to_its_base(self):
        pinned = scanned(
            "openresty:\n  image: openresty/openresty\n  version: 1.0-alpine\n"
            "  custom: true\n"
        )
        self.assertEqual(
            pinned.bases,
            {
                "openresty_custom:1.0-alpine": (
                    "docker.io/openresty/openresty:1.0-alpine",
                )
            },
        )

    def test_a_custom_build_maps_to_every_base_its_version_variants_select(self):
        pinned = scanned(
            "libretranslate:\n  image: libretranslate/libretranslate\n"
            "  version: v1.10.0\n  version_variants:\n    - '-cuda'\n"
            "  custom: true\n"
        )
        self.assertEqual(
            list(pinned.bases.values()),
            [(f"{LIBRETRANSLATE}:v1.10.0", f"{LIBRETRANSLATE}:v1.10.0-cuda")],
        )

    def test_a_version_variant_tag_is_pinned(self):
        pinned = scanned(
            "libretranslate:\n  image: libretranslate/libretranslate\n"
            "  version: v1.10.0\n  version_variants:\n    - '-cuda'\n"
        )
        variant = upstream("libretranslate/libretranslate:v1.10.0-cuda", PREFIX, pinned)
        self.assertTrue(pinned.current(variant))

    def test_a_digest_pin_keeps_the_image_its_container_runs_current(self):
        pinned = scanned(f"postgres:\n  image: postgres\n  version: '{DIGEST}'\n")
        for label in (f"postgres@{DIGEST}", f"{MIRROR}/docker.io/postgres@{DIGEST}"):
            with self.subTest(label=label):
                self.assertTrue(pinned.current(upstream(label, PREFIX, pinned)))

    def test_negative_control_an_unpinned_digest_image_is_not_current(self):
        pinned = scanned(f"postgres:\n  image: postgres\n  version: '{DIGEST}'\n")
        self.assertFalse(pinned.current(upstream(f"redis@{DIGEST}", PREFIX, pinned)))

    def test_negative_control_a_pulled_image_is_no_local_build(self):
        pinned = scanned("redis:\n  image: redis\n  version: '8'\n")
        self.assertFalse(pinned.current("redis_custom:8"))

    def test_a_named_custom_build_is_keyed_by_its_own_name(self):
        pinned = scanned("edge:\n  image: nginx\n  version: '1'\n  custom: proxy\n")
        self.assertEqual(list(pinned.bases), ["proxy_custom:1"])

    def test_a_custom_build_without_an_image_maps_to_no_base(self):
        pinned = scanned("openresty:\n  version: '1'\n  custom: true\n")
        self.assertEqual(
            (pinned.bases, pinned.sources), ({"openresty_custom:1": ()}, frozenset())
        )

    def test_a_service_without_a_version_pins_nothing(self):
        pinned = scanned("redis:\n  image: redis\n  custom: true\n")
        self.assertEqual(pinned, Pins(frozenset(), {}))

    def test_a_services_file_that_is_no_mapping_pins_nothing(self):
        self.assertEqual(scanned("- redis\n- nginx\n"), Pins(frozenset(), {}))

    def test_a_service_that_is_no_mapping_is_skipped(self):
        pinned = scanned("broken: redis\nredis:\n  image: redis\n  version: '8'\n")
        self.assertEqual(pinned.sources, frozenset({"docker.io/library/redis:8"}))

    def test_a_checkout_without_roles_pins_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(pins(Path(root)), Pins(frozenset(), {}))


class TestHostImage(unittest.TestCase):
    def test_the_host_image_is_marked_as_a_host_scan(self):
        self.assertTrue(host_image("debian").startswith(HOST))

    def test_each_distro_gets_its_own_host_image(self):
        self.assertNotEqual(host_image("debian"), host_image("arch"))


class TestUnprefixed(unittest.TestCase):
    def test_a_node_registry_is_stripped(self):
        self.assertEqual(unprefixed(f"{NODE}/{NGINX}"), NGINX)

    def test_every_leading_private_registry_is_stripped(self):
        self.assertEqual(unprefixed(f"{NODE}/localhost/{NGINX}"), NGINX)

    def test_negative_control_a_public_registry_is_kept(self):
        self.assertEqual(
            unprefixed("quay.io/keycloak/keycloak:26.8.2"),
            "quay.io/keycloak/keycloak:26.8.2",
        )

    def test_a_name_without_registry_is_kept(self):
        self.assertEqual(unprefixed(LOCAL), LOCAL)


class TestUpstream(unittest.TestCase):
    def test_a_digest_is_dropped(self):
        self.assertEqual(upstream(f"{NGINX}@sha256:abc", PREFIX, PINS), NGINX)

    def test_a_mirror_copy_names_its_upstream_pull_reference(self):
        self.assertEqual(upstream(MIRROR_NGINX, PREFIX, PINS), NGINX)

    def test_a_mirror_copy_names_its_upstream_even_when_unpinned(self):
        unpinned = Pins(frozenset(), {})
        self.assertEqual(upstream(MIRROR_NGINX, PREFIX, unpinned), NGINX)

    def test_a_node_served_mirror_copy_names_its_upstream(self):
        self.assertEqual(upstream(f"{NODE}/{MIRROR_NGINX}", PREFIX, PINS), NGINX)

    def test_negative_control_a_mirror_of_another_prefix_runs_as_is(self):
        self.assertEqual(upstream(MIRROR_NGINX, "other", PINS), MIRROR_NGINX)

    def test_negative_control_a_public_registry_host_is_kept(self):
        for name in ("quay.io/keycloak/keycloak:26.8.2", "nested-src/debian"):
            self.assertEqual(upstream(name, PREFIX, PINS), name)

    def test_a_pinned_short_name_files_under_its_pull_reference(self):
        self.assertEqual(upstream("nginx:1.31-alpine", PREFIX, PINS), NGINX)

    def test_negative_control_an_unpinned_short_name_runs_as_is(self):
        self.assertEqual(
            upstream("nginx:1.30-alpine", PREFIX, PINS), "nginx:1.30-alpine"
        )

    def test_a_local_build_runs_as_is(self):
        self.assertEqual(upstream(f"{NODE}/{LOCAL}", PREFIX, PINS), LOCAL)


if __name__ == "__main__":
    unittest.main()
