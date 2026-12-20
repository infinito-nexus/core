"""Reject a digest pin where the registry publishes semver tags.

The digest is the fallback for upstreams that offer no orderable tag; taking it
anyway opts the entry out of the freshness pipeline for no gain. Declare the
choice with ``# nocheck: docker-digest`` on the ``version:`` line or the one
above it: a tag whose bytes moved is worth pinning past, even though the tag
exists. A pin that is neither a semver tag nor a digest is the offline lint
``tests/lint/repository/test_rolling_pins_declared.py``'s business.

Opt-in external test: it reads live third-party registries and runs only under
the external suite.
"""

from __future__ import annotations

import concurrent.futures
import unittest

from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import read_text
from utils.docker.image.discovery import iter_role_images
from utils.docker.image.pin import DIGEST, RULE_BY_CLASS, pin_class
from utils.docker.registry import fetch_registry_tags
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.update.base import is_semver, resolve_max_fetch_workers
from utils.update.docker import is_supported_registry

from . import PROJECT_ROOT


def _pull_image(ref) -> str:
    return ref.name if ref.registry == "docker.io" else f"{ref.registry}/{ref.name}"


def _declared(ref, rule: str) -> bool:
    """Whether the ``version:`` line carrying this pin opts out of *rule*."""
    path = PROJECT_ROOT / "roles" / ref.role / ROLE_FILE_META_SERVICES
    lines = read_text(path).splitlines()
    needle = ref.version.strip()
    numbers = [
        number
        for number, line in enumerate(lines, start=1)
        if line.split("#", 1)[0].strip().startswith("version:")
        and needle in line.split("#", 1)[0]
    ]
    return bool(numbers) and all(
        is_suppressed_at(lines, number, rule) for number in numbers
    )


def _offers_semver(image: str) -> bool:
    return any(is_semver(tag) for tag in fetch_registry_tags(image))


class TestImagePinPolicy(unittest.TestCase):
    """A digest pin is justified or replaced by the semver tag."""

    def test_a_digest_is_rejected_where_semver_is_published(self) -> None:
        refs = [
            ref
            for ref in iter_role_images(PROJECT_ROOT)
            if pin_class(ref.version) == DIGEST
            and is_supported_registry(ref.name)
            and not _declared(ref, RULE_BY_CLASS[DIGEST])
        ]
        if not refs:
            self.skipTest("no undeclared digest pins to check")

        images = {_pull_image(ref) for ref in refs}
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=resolve_max_fetch_workers()
        ) as pool:
            offers = dict(zip(images, pool.map(_offers_semver, images), strict=True))

        offenders = [
            f"  roles/{ref.role}/{ROLE_FILE_META_SERVICES}: {ref.service} pins a "
            f"digest while {_pull_image(ref)} publishes semver tags"
            for ref in refs
            if offers.get(_pull_image(ref))
        ]

        if offenders:
            listing = "\n".join(sorted(offenders))
            self.fail(
                "A digest is the fallback for an upstream that publishes no "
                "orderable tag. These have one, so the digest only hides them "
                f"from the update job. Use the tag, or declare why not with "
                f"`# nocheck: {RULE_BY_CLASS[DIGEST]}`:\n{listing}"
            )


if __name__ == "__main__":
    unittest.main()
