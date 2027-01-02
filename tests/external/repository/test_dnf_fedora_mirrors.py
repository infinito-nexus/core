# covers: meta/mirrors/fedora.txt roles/sys-os/meta/services.yml
from __future__ import annotations

import concurrent.futures
import unittest
import urllib.error
import urllib.request
import warnings

from utils.distros import dev_runtime_image
from utils.mirrors import FEDORA, mirrors_of

ARCHITECTURES = ("x86_64", "aarch64")
FOLDERS = (
    "releases/{release}/Everything/{arch}/os",
    "updates/{release}/Everything/{arch}",
)
TIMEOUT_SECONDS = 20
USER_AGENT = "infinito-nexus mirror check"


def status(url: str) -> int:
    """
    Args:
        url: a package list of a mirror.

    Returns:
        The HTTP status the mirror answers with.

    Raises:
        OSError: it does not answer.
    """
    request = urllib.request.Request(  # noqa: S310 - https mirror URLs of the repository only
        url, method="HEAD", headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - https mirror URLs of the repository only
            return response.status
    except urllib.error.HTTPError as refused:
        return refused.code


class TestDnfFedoraMirrors(unittest.TestCase):
    def test_every_mirror_serves_the_release_in_use(self) -> None:
        release = dev_runtime_image("fedora").rpartition(":")[2]
        lists = [
            f"{mirror.rstrip('/')}/{folder.format(release=release, arch=arch)}/repodata/repomd.xml"
            for mirror in mirrors_of(FEDORA)
            for folder in FOLDERS
            for arch in ARCHITECTURES
        ]
        with concurrent.futures.ThreadPoolExecutor(len(lists)) as pool:
            asked = {url: pool.submit(status, url) for url in lists}
        answered = {}
        for url, answer in asked.items():
            if answer.exception() is None:
                answered[url] = answer.result()
            else:
                warnings.warn(f"{url}: {answer.exception()}", stacklevel=1)
        self.assertTrue(answered, "no Fedora mirror answered, so nothing was verified")
        self.assertEqual(
            {url: code for url, code in answered.items() if code in (403, 404, 410)}, {}
        )


if __name__ == "__main__":
    unittest.main()
