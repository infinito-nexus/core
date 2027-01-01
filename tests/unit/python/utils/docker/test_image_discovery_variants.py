# covers: meta/categories.yml meta/distros.yml meta/lifecycle.yml roles/**
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.docker.image.discovery import iter_mirrored_images, iter_role_images
from utils.roles.mapping import ROLE_FILE_META_SERVICES

BASE = """---
engine:
  image: libretranslate/libretranslate
  version: v1.9.6
"""

WITH_VARIANTS = """---
engine:
  image: libretranslate/libretranslate
  version: v1.9.6
  version_variants:
    - "-cuda"
"""


COMMIT = "d1be6fde11ac6e0407606b4e42fe72d34add8037"

WITH_ARCHITECTURE_TAGS = f"""---
speech:
  image: ghcr.io/ggml-org/whisper.cpp
  version: main-{COMMIT}
  architecture_tags:
    arm64:
      prefix: main-
      replacement: main-arm64-
"""


WITH_NESTED = """---
cache:
  image: registry
  version: "3"
  proxy:
    image: acme/proxy
    version: 0.8.0
"""


def _refs(services_yaml: str) -> list:
    with tempfile.TemporaryDirectory() as tmp:
        services = Path(tmp) / "roles" / "svc-demo" / ROLE_FILE_META_SERVICES
        services.parent.mkdir(parents=True)
        services.write_text(services_yaml, encoding="utf-8")
        return list(iter_role_images(Path(tmp)))


class TestImageDiscoveryArchitectureTags(unittest.TestCase):
    def test_the_derived_arm64_tag_yields_its_own_ref(self) -> None:
        refs = {
            (ref.version, ref.architecture, ref.derived)
            for ref in _refs(WITH_ARCHITECTURE_TAGS)
        }

        self.assertEqual(
            {(f"main-{COMMIT}", "", False), (f"main-arm64-{COMMIT}", "arm64", True)},
            refs,
        )

    def test_the_arm64_ref_pulls_from_the_same_image(self) -> None:
        sources = {ref.source for ref in _refs(WITH_ARCHITECTURE_TAGS)}

        self.assertIn(f"ghcr.io/ggml-org/whisper.cpp:main-arm64-{COMMIT}", sources)

    def test_a_service_without_architecture_tags_yields_no_arch_ref(self) -> None:
        self.assertEqual({""}, {ref.architecture for ref in _refs(BASE)})

    def test_a_pin_that_lost_the_rewritten_prefix_fails_the_scan(self) -> None:
        with self.assertRaises(ValueError):
            _refs(WITH_ARCHITECTURE_TAGS.replace(f"main-{COMMIT}", "v1.9.6"))


class TestImageDiscoveryVersionVariants(unittest.TestCase):
    def _versions(self, services_yaml: str) -> set[str]:
        with tempfile.TemporaryDirectory() as tmp:
            services = Path(tmp) / "roles" / "svc-demo" / ROLE_FILE_META_SERVICES
            services.parent.mkdir(parents=True)
            services.write_text(services_yaml, encoding="utf-8")
            return {ref.version for ref in iter_role_images(Path(tmp))}

    def test_a_role_without_variants_yields_only_the_declared_version(self) -> None:
        self.assertEqual({"v1.9.6"}, self._versions(BASE))

    def test_each_variant_suffix_yields_its_own_ref(self) -> None:
        self.assertEqual({"v1.9.6", "v1.9.6-cuda"}, self._versions(WITH_VARIANTS))

    def test_the_variant_ref_carries_the_derived_pull_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = Path(tmp) / "roles" / "svc-demo" / ROLE_FILE_META_SERVICES
            services.parent.mkdir(parents=True)
            services.write_text(WITH_VARIANTS, encoding="utf-8")
            sources = {ref.source for ref in iter_role_images(Path(tmp))}

        self.assertIn("docker.io/libretranslate/libretranslate:v1.9.6-cuda", sources)

    def test_only_the_variant_ref_is_marked_derived(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = Path(tmp) / "roles" / "svc-demo" / ROLE_FILE_META_SERVICES
            services.parent.mkdir(parents=True)
            services.write_text(WITH_VARIANTS, encoding="utf-8")
            derived = {ref.version: ref.derived for ref in iter_role_images(Path(tmp))}

        self.assertEqual({"v1.9.6": False, "v1.9.6-cuda": True}, derived)

    def test_the_mirror_leaves_out_a_service_that_opts_out_with_its_variants(
        self,
    ) -> None:
        for policy, mirrored in (
            ("skip", set()),
            ("force", {"v1.9.6", "v1.9.6-cuda"}),
        ):
            with self.subTest(policy=policy), tempfile.TemporaryDirectory() as tmp:
                services = Path(tmp) / "roles" / "svc-demo" / ROLE_FILE_META_SERVICES
                services.parent.mkdir(parents=True)
                services.write_text(
                    f"{WITH_VARIANTS}  mirror_policy: {policy}\n", encoding="utf-8"
                )
                self.assertEqual(
                    mirrored, {ref.version for ref in iter_mirrored_images(Path(tmp))}
                )
                self.assertEqual(
                    {"v1.9.6", "v1.9.6-cuda"},
                    {ref.version for ref in iter_role_images(Path(tmp))},
                )

    def test_blank_and_non_list_variants_are_ignored(self) -> None:
        for declaration in (
            '  version_variants: "-cuda"\n',
            "  version_variants:\n    - '   '\n",
        ):
            with self.subTest(declaration=declaration):
                self.assertEqual({"v1.9.6"}, self._versions(BASE + declaration))


class TestNestedImages(unittest.TestCase):
    def test_a_block_below_an_entity_is_an_image_of_that_entity(self) -> None:
        refs = {ref.service: ref for ref in _refs(WITH_NESTED)}

        self.assertEqual({"cache", "cache.proxy"}, set(refs))
        self.assertEqual("docker.io/acme/proxy:0.8.0", refs["cache.proxy"].source)
        self.assertEqual("cache", refs["cache.proxy"].entity)

    def test_the_images_of_a_list_are_no_part_of_the_deploy(self) -> None:
        listed = "test:\n  pulled:\n    - image: acme/probe\n      version: 1.0.0\n"

        self.assertEqual([], _refs(listed))

    def test_a_block_without_a_version_or_image_yields_nothing(self) -> None:
        for left_out in ("image: acme/proxy", "version: 0.8.0"):
            with self.subTest(left_out=left_out):
                text = WITH_NESTED.replace(f"    {left_out}\n", "")
                self.assertEqual(["cache"], [ref.service for ref in _refs(text)])

    def test_a_block_follows_its_entity_off_the_mirror_unless_it_says_otherwise(
        self,
    ) -> None:
        skipped = "  mirror_policy: skip\n"
        for policy, mirrored in (
            (skipped, set()),
            (f"  {skipped}", {"cache"}),
            (f"    mirror_policy: force\n{skipped}", {"cache.proxy"}),
        ):
            with self.subTest(policy=policy):
                refs = _refs(f"{WITH_NESTED}{policy}")
                self.assertEqual(
                    mirrored, {ref.service for ref in refs if ref.mirrored}
                )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
