# covers: roles/web-app-matrix/** roles/web-app-matrix/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.docker.image.discovery import iter_role_images

_ROLE = "web-app-matrix"
_ROLE_DIR = PROJECT_ROOT / "roles" / _ROLE
_MDAD_VARS = _ROLE_DIR / "templates/flavor/ansible/vars.yml.j2"
_IMAGE_LOOKUP = re.compile(
    r"^(?P<var>\w+_container_image): \"\{\{ lookup\('image', application_id, "
    r"'(?P<key>[\w-]+)', tag_only=True\) \}\}\"$",
    re.MULTILINE,
)


def _routed_images() -> dict[str, str]:
    """
    Returns:
        ``{<MDAD image variable>: <meta/services.yml key>}``.
    """
    return {
        match["var"]: match["key"]
        for match in _IMAGE_LOOKUP.finditer(read_text(str(_MDAD_VARS)))
    }


class TestMdadImagesMirrored(unittest.TestCase):
    def test_the_mirror_sync_discovers_every_routed_image(self) -> None:
        discovered = {
            ref.service: ref
            for ref in iter_role_images(PROJECT_ROOT)
            if ref.role == _ROLE and not ref.derived
        }
        for var, key in _routed_images().items():
            with self.subTest(var=var, key=key):
                self.assertIn(
                    key,
                    discovered,
                    f"the mirror sync never sees services.{key}, so CI has no "
                    f"GHCR copy for {var} to pull",
                )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
