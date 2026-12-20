"""Fail when a pin declared ``# nocheck: rolling`` has a release to move to.

A rolling pin is the fallback for an upstream that publishes no version an
updater can order. Once the upstream does publish semver tags, the pin belongs
on a release: the fixed update run then moves it with a level label the
patch-only merge can judge, instead of the nightly rolling run moving it with
none. A failed lookup lists no tag and never fails the test.

Opt-in external test: it reads live repositories and registries and runs only
under the external suite.
"""

from __future__ import annotations

import concurrent.futures
import unittest

from utils.cache.files import read_text, repository_files
from utils.update import rolling
from utils.update.base import resolve_max_fetch_workers
from utils.update.inventory import iter_pins

from . import PROJECT_ROOT


def _releases(pin) -> list[str]:
    return sorted(rolling.release_tags(pin.tags(), pin.value))


class TestRollingUpstreams(unittest.TestCase):
    def test_no_rolling_pin_where_the_upstream_publishes_semver_tags(self) -> None:
        declared = [
            pin
            for pin in iter_pins(PROJECT_ROOT, repository_files())
            if rolling.is_declared(read_text(str(pin.path)).splitlines(), pin.line)
        ]
        if not declared:
            self.skipTest("no pin is declared rolling")

        with concurrent.futures.ThreadPoolExecutor(
            max_workers=resolve_max_fetch_workers()
        ) as pool:
            releases = list(pool.map(_releases, declared))

        offenders = [
            f"- {pin.path.relative_to(PROJECT_ROOT)}:{pin.line} {pin.kind} "
            f"{pin.value!r}: upstream publishes {', '.join(found[-3:])}"
            for pin, found in zip(declared, releases, strict=True)
            if found
        ]
        self.assertEqual(
            offenders,
            [],
            "These pins are declared rolling, yet their upstream publishes "
            f"semver tags. Pin a release and drop `# nocheck: {rolling.RULE}`:\n"
            + "\n".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()
