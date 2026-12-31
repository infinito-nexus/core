"""Compare the login host every vendor registry names with the one its cache trusts.

External because only the vendor's live answer shows where its login sits. The
check asks ``https://<vendor>/v2/`` once for each registry a role image names.
A cache ignores a login on a host it does not trust, so every pull through it
would fail although the vendor is up.
"""

from __future__ import annotations

import re
import unittest
import urllib.error
import urllib.request

from plugins.lookup.registry_vendors import cacheable
from utils.annotations.message import warning
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.docker.redirect import OPENER
from utils.env.handlers.infinito.cache.registries import image_registries
from utils.roles.mapping import ROLE_FILE_META_SERVICES

SERVICES = PROJECT_ROOT / "roles" / "svc-registry-cache" / ROLE_FILE_META_SERVICES
BEARER = re.compile(r'^Bearer\b.*\brealm="(?P<origin>[a-z]+://[^/"]+)', re.IGNORECASE)
TIMEOUT_SECONDS = 15


def login_origin(vendor: str) -> str | None:
    """Args:
        vendor: a registry host.

    Returns:
        The origin of the token login its ``/v2/`` names, or None when it asks
        for no token.

    Raises:
        OSError: the registry gave no usable answer.
    """
    request = urllib.request.Request(
        f"https://{vendor}/v2/", headers={"User-Agent": "infinito-nexus-tests"}
    )
    try:
        with OPENER.open(request, timeout=TIMEOUT_SECONDS):
            return None
    except urllib.error.HTTPError as exc:
        if exc.code != 401:
            raise
        challenges = exc.headers.get_all("WWW-Authenticate") or []
    matches = filter(None, map(BEARER.match, challenges))
    return next((match["origin"] for match in matches), None)


class TestTrustedRealms(unittest.TestCase):
    def test_every_vendor_logs_in_where_its_cache_trusts_it(self) -> None:
        trusted = load_yaml(str(SERVICES))["vendor"]["trusted_realms"]
        for vendor in filter(cacheable, image_registries()):
            with self.subTest(vendor=vendor):
                try:
                    origin = login_origin(vendor)
                except OSError as exc:
                    warning(
                        f"the login host of {vendor} was not checked ({exc})",
                        title="registry login host unverified",
                        file=str(SERVICES.relative_to(PROJECT_ROOT)),
                    )
                    self.skipTest(f"{vendor} unreachable")
                if origin is None:
                    continue
                self.assertEqual(
                    origin,
                    trusted.get(vendor, f"https://{vendor}"),
                    f"declare the login host of {vendor} under "
                    "services.vendor.trusted_realms",
                )


if __name__ == "__main__":
    unittest.main()
